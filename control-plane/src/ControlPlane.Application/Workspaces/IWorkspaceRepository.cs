namespace ControlPlane.Application.Workspaces;

/// <summary>
/// Persistence port for the workspace registry. Implemented by the
/// SQLite adapter in Infrastructure; unit tests may use an in-memory
/// fake. The uniqueness rules are enforced here (against the rows
/// other than <paramref name="excludeId"/>), so the domain layer stays
/// free of storage concerns.
/// </summary>
public interface IWorkspaceRepository
{
    /// <summary>Every entry, ordered by name (case-insensitive).</summary>
    Task<IReadOnlyList<WorkspaceEntry>> List(CancellationToken cancellationToken = default);

    /// <summary>
    /// One entry by id; throws <see cref="WorkspaceNotFoundError"/>
    /// when the id is unknown (ids must already be format-validated).
    /// </summary>
    Task<WorkspaceEntry> Get(string workspaceId, CancellationToken cancellationToken = default);

    /// <summary>
    /// Inserts one validated entry; throws
    /// <see cref="DuplicateEntryError"/> on a name (case-insensitive)
    /// or data-dir (case-insensitive) collision with another entry.
    /// </summary>
    Task<WorkspaceEntry> Insert(string workspaceId, ValidatedWorkspace fields, double now,
        CancellationToken cancellationToken = default);

    /// <summary>
    /// Updates one validated entry's fields (and the <c>updated</c>
    /// timestamp); throws <see cref="WorkspaceNotFoundError"/> when
    /// the id is unknown, <see cref="DuplicateEntryError"/> on a
    /// collision with another entry (excluding <paramref name="excludeId"/>).
    /// </summary>
    Task<WorkspaceEntry> Update(string workspaceId, string excludeId, ValidatedWorkspace fields,
        double now, CancellationToken cancellationToken = default);

    /// <summary>
    /// Forgets one entry. Throws
    /// <see cref="WorkspaceNotFoundError"/> when the id is unknown.
    /// </summary>
    Task Delete(string workspaceId, CancellationToken cancellationToken = default);
}
