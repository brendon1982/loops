namespace ControlPlane.Application.Workspaces;

/// <summary>
/// Registry CRUD use cases (list / get / create / update / delete).
/// All value validation lives in <see cref="WorkspaceFields"/>;
/// uniqueness is the repository's job. Update semantics: a <c>null</c>
/// patch field means "leave unchanged"; <c>""</c> on worktree_root /
/// dist_dir / launch_command is an explicit reset value. Delete only
/// forgets the entry — the workspace's data location is never touched.
/// Supervision concerns (running-instance refusal, launch_command at
/// launch time) belong to later goals and are deliberately absent.
/// </summary>
public sealed class WorkspaceUseCases
{
    private readonly IWorkspaceRepository _repository;
    private readonly IIdGenerator _ids;
    private readonly IClock _clock;

    public WorkspaceUseCases(IWorkspaceRepository repository, IIdGenerator ids, IClock clock)
    {
        _repository = repository;
        _ids = ids;
        _clock = clock;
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
        _repository.Delete(WorkspaceFields.ValidateId(workspaceId));
    }
}
