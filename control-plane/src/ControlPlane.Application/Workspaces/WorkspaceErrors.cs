namespace ControlPlane.Application.Workspaces;

/// <summary>
/// The entry failed validation (a value rule). The endpoint layer maps
/// this to 400 — the message is served verbatim as <c>{"error": ...}</c>.
/// </summary>
public class RegistryValidationError : Exception
{
    public RegistryValidationError(string message) : base(message)
    {
    }
}

/// <summary>
/// The entry collides with another entry's name or data dir. Distinct
/// from plain validation so the endpoint layer can answer 409.
/// </summary>
public sealed class DuplicateEntryError : RegistryValidationError
{
    public DuplicateEntryError(string message) : base(message)
    {
    }
}

/// <summary>
/// No registry entry exists under the given id (unknown or malformed
/// ids — malformed ids are "not found", never a bad request). Mapped
/// to 404.
/// </summary>
public sealed class WorkspaceNotFoundError : Exception
{
    public WorkspaceNotFoundError(string message) : base(message)
    {
    }
}
