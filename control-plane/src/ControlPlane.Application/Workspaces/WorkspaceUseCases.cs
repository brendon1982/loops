using ControlPlane.Application.Peers;
using ControlPlane.Application.Supervision;
using ControlPlane.Kernel.Ports;

namespace ControlPlane.Application.Workspaces;

/// <summary>
/// Registry CRUD use cases (list / get / create / update / delete).
/// All value validation lives in <see cref="WorkspaceFields"/>;
/// uniqueness is the repository's job. Update semantics: an absent or
/// <c>null</c> patch field means "leave unchanged"; <c>""</c> on
/// worktree_root / dist_dir / launch_command is an explicit reset
/// value. Delete only forgets the entry — the workspace's data
/// location is never touched.
///
/// Create resolves omitted <c>data_dir</c> / <c>port</c> through
/// <see cref="WorkspaceDefaults"/> BEFORE validation, so the resolved
/// values pass the normal checks and are stored like any explicit
/// value. Because the resolution scan and the insert are not one
/// atomic transaction, a default-resolved value that loses a
/// uniqueness race against a concurrent writer triggers a bounded
/// re-resolve-and-retry (max <see cref="CreateMaxAttempts"/> total
/// attempts); explicit values never retry — a caller-supplied
/// collision is simply rejected, not raced.
///
/// Delete is refused while the entry's instance is running
/// under this control plane (a workspace this control plane is
/// serving can never be forgotten out from under it; only instances
/// it launched count — an externally started server on the entry's
/// port does not block deletion).
/// </summary>
public sealed class WorkspaceUseCases
{
    /// <summary>
    /// Attempts for a create whose default-resolved field lost a race
    /// against a concurrent writer.
    /// </summary>
    public const int CreateMaxAttempts = 3;

    private readonly IWorkspaceRepository _repository;
    private readonly IIdGenerator _ids;
    private readonly IClock _clock;
    private readonly IInstanceRunningProbe? _runningProbe;
    private readonly WorkspaceDefaults? _defaults;

    public WorkspaceUseCases(IWorkspaceRepository repository, IIdGenerator ids, IClock clock,
        IInstanceRunningProbe? runningProbe = null, WorkspaceDefaults? defaults = null)
    {
        _repository = repository;
        _ids = ids;
        _clock = clock;
        _runningProbe = runningProbe;
        _defaults = defaults;
    }

    public Task<IReadOnlyList<WorkspaceEntry>> List(
        CancellationToken cancellationToken = default) =>
        _repository.List(cancellationToken);

    public async Task<WorkspaceEntry> Get(string workspaceId,
        CancellationToken cancellationToken = default)
    {
        return await _repository.Get(WorkspaceFields.ValidateId(workspaceId), cancellationToken);
    }

    public async Task<WorkspaceEntry> Create(WorkspacePatch patch,
        CancellationToken cancellationToken = default)
    {
        var name = patch.Name.RequireValue("name");
        var workspaceDirectory = patch.WorkspaceDirectory.RequireValue("workspace_directory");

        // Only the omitted (default-resolved) fields participate in the
        // race retry: a caller-supplied collision stays a plain
        // rejection. Each round branches on its own outcome record —
        // never on mutated state. A collision round re-resolves the
        // raced default-resolved fields from scratch on the next round
        // (the patch's omitted-ness drives that: a null seed means
        // "scan against fresh registry state").
        var omittedDataDir = !patch.DataDir.IsValue;
        var omittedPort = !patch.Port.IsValue;
        if ((omittedDataDir || omittedPort) && _defaults is null)
        {
            throw new RegistryValidationError(
                "data_dir and port must be provided when the defaults resolver is unavailable.");
        }

        DuplicateEntryError? lastCollision = null;
        for (var attempt = 1; attempt <= CreateMaxAttempts; attempt++)
        {
            var outcome = await CreateAttempt(patch, name, workspaceDirectory,
                omittedDataDir ? null : patch.DataDir.Value,
                omittedPort ? null : patch.Port.Value,
                omittedDataDir, omittedPort, cancellationToken);

            switch (outcome)
            {
                case CreatedEntry created:
                    return created.Entry;
                case RetryCreate retry:
                    lastCollision = retry.Collision;
                    break;
            }
        }

        // The attempts are exhausted: re-raise the last collision.
        // (Every round that collided was a default-resolved one, so
        // the final round leaves a collision recorded here.)
        throw lastCollision;
    }

    // One bounded-create round: resolve whatever still needs it,
    // insert, and report the outcome. A collision on a
    // default-resolved field yields a RetryCreate carrying the
    // collision; an explicit value's collision never retries (the
    // filter lets it propagate).
    private async Task<CreateAttemptOutcome> CreateAttempt(
        WorkspacePatch patch, string name, string workspaceDirectory,
        string? dataDir, long? port,
        bool omittedDataDir, bool omittedPort,
        CancellationToken cancellationToken)
    {
        if (omittedDataDir || omittedPort)
        {
            (dataDir, port) = await ResolveDefaults(
                workspaceDirectory, dataDir, port, cancellationToken);
        }

        try
        {
            var fields = WorkspaceFields.Validate(
                name, workspaceDirectory, dataDir,
                patch.WorktreeRoot.MergeValue, patch.DistDir.MergeValue,
                patch.LaunchCommand.MergeValue, port);
            var now = _clock.NowUnixSeconds;
            var entry = await _repository.Insert(_ids.NewId(), fields, now, cancellationToken);
            return new CreatedEntry(entry);
        }
        catch (DuplicateEntryError exc) when (omittedDataDir || omittedPort)
        {
            // A race on a default-resolved field can surface as the
            // pre-write uniqueness check or the unique-index
            // backstop; both are retryable while a default-resolved
            // value could still change.
            return new RetryCreate(exc);
        }
    }

    private abstract record CreateAttemptOutcome;
    private sealed record CreatedEntry(WorkspaceEntry Entry) : CreateAttemptOutcome;
    private sealed record RetryCreate(DuplicateEntryError Collision) : CreateAttemptOutcome;

    public async Task<WorkspaceEntry> Update(string workspaceId, WorkspacePatch patch,
        CancellationToken cancellationToken = default)
    {
        var id = WorkspaceFields.ValidateId(workspaceId);
        var existing = await _repository.Get(id, cancellationToken);
        var fields = WorkspaceFields.Validate(
            patch.Name.MergeValue ?? existing.Name,
            patch.WorkspaceDirectory.MergeValue ?? existing.WorkspaceDirectory,
            patch.DataDir.MergeValue ?? existing.DataDir,
            patch.WorktreeRoot.MergeValue ?? existing.WorktreeRoot,
            patch.DistDir.MergeValue ?? existing.DistDir,
            patch.LaunchCommand.MergeValue ?? existing.LaunchCommand,
            patch.Port.MergeValue ?? existing.Port);
        return await _repository.Update(id, id, fields, _clock.NowUnixSeconds, cancellationToken);
    }

    public async Task Delete(string workspaceId,
        CancellationToken cancellationToken = default)
    {
        var id = WorkspaceFields.ValidateId(workspaceId);
        var entry = await _repository.Get(id, cancellationToken);
        if (_runningProbe?.IsRunning(id) == true)
        {
            throw new InstanceRunningDeleteRefusalError(
                $"Cannot delete workspace '{entry.Name}' while its instance is running "
                + "(pid held by the launch manager). Stop it first.");
        }

        await _repository.Delete(id, cancellationToken);
    }

    private async Task<(string? DataDir, long? Port)> ResolveDefaults(
        string workspaceDirectory, string? dataDir, long? port,
        CancellationToken cancellationToken)
    {
        // Resolution happens only for the omitted value; the resolved
        // values flow through the same validation as explicit ones.
        // The app-data root and the port scan are injectable seams, so
        // tests never touch the real profile or bind real ports.
        if (dataDir is null)
        {
            dataDir = _defaults!.DefaultDataDir(
                workspaceDirectory,
                (await _repository.List(cancellationToken)).Select(entry => entry.DataDir));
        }

        if (port is null)
        {
            port = _defaults!.DefaultPort(
                (await _repository.List(cancellationToken)).Select(entry => entry.Port));
        }

        return (dataDir, port);
    }
}