using ControlPlane.Application.Supervision;

namespace ControlPlane.Application.Workspaces;

/// <summary>
/// Registry CRUD use cases (list / get / create / update / delete).
/// All value validation lives in <see cref="WorkspaceFields"/>;
/// uniqueness is the repository's job. Update semantics: a <c>null</c>
/// patch field means "leave unchanged"; <c>""</c> on worktree_root /
/// dist_dir / launch_command is an explicit reset value. Delete only
/// forgets the entry — the workspace's data location is never touched.
///
/// Delete is refused with 409 while the entry's instance is running
/// under this control plane (the Python plane's gate: a workspace this
/// control plane is serving can never be forgotten out from under it;
/// only instances it launched count — an externally started server on
/// the entry's port does not block deletion).
/// </summary>
public sealed class WorkspaceUseCases
{
    private readonly IWorkspaceRepository _repository;
    private readonly IIdGenerator _ids;
    private readonly IClock _clock;
    private readonly IInstanceRunningProbe? _runningProbe;

    public WorkspaceUseCases(IWorkspaceRepository repository, IIdGenerator ids, IClock clock,
        IInstanceRunningProbe? runningProbe = null)
    {
        _repository = repository;
        _ids = ids;
        _clock = clock;
        _runningProbe = runningProbe;
    }

    public IReadOnlyList<WorkspaceEntry> List() => _repository.List();

    public WorkspaceEntry Get(string workspaceId)
    {
        return _repository.Get(WorkspaceFields.ValidateId(workspaceId));
    }

    public WorkspaceEntry Create(WorkspacePatch patch)
    {
        // Create-time default resolution (omitted data_dir/port) is a
        // later goal; for now the omission surfaces as a clean 400
        // instead of a guessed value.
        if (patch.Port is null)
        {
            throw new RegistryValidationError("port must be provided at create time.");
        }
        var fields = WorkspaceFields.Validate(
            patch.Name,
            patch.WorkspaceDirectory,
            patch.DataDir,
            patch.WorktreeRoot,
            patch.DistDir,
            patch.LaunchCommand,
            patch.Port);
        var now = _clock.NowUnixSeconds;
        return _repository.Insert(_ids.NewId(), fields, now);
    }

    public WorkspaceEntry Update(string workspaceId, WorkspacePatch patch)
    {
        var id = WorkspaceFields.ValidateId(workspaceId);
        var existing = _repository.Get(id);
        var fields = WorkspaceFields.Validate(
            patch.Name ?? existing.Name,
            patch.WorkspaceDirectory ?? existing.WorkspaceDirectory,
            patch.DataDir ?? existing.DataDir,
            patch.WorktreeRoot ?? existing.WorktreeRoot,
            patch.DistDir ?? existing.DistDir,
            patch.LaunchCommand ?? existing.LaunchCommand,
            patch.Port ?? existing.Port);
        return _repository.Update(id, id, fields, _clock.NowUnixSeconds);
    }

    public void Delete(string workspaceId)
    {
        var id = WorkspaceFields.ValidateId(workspaceId);
        var entry = _repository.Get(id);
        if (_runningProbe?.IsRunning(id) == true)
        {
            throw new InstanceRunningDeleteRefusalError(
                $"Cannot delete workspace '{entry.Name}' while its instance is running "
                + "(pid held by the launch manager). Stop it first.");
        }

        _repository.Delete(id);
    }
}
