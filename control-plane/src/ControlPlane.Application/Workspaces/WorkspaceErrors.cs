namespace ControlPlane.Application.Workspaces;

/// <summary>
/// The entry failed validation (a value rule). The message is caller-
/// facing: it describes the offending value in full.
/// </summary>
public class RegistryValidationError : Exception
{
    public RegistryValidationError(string message) : base(message)
    {
    }
}

/// <summary>
/// The entry collides with another entry's name or data dir. Distinct
/// from plain validation so a collision is never reported as a bad
/// value.
/// </summary>
public sealed class DuplicateEntryError : RegistryValidationError
{
    public DuplicateEntryError(string message) : base(message)
    {
    }
}

/// <summary>
/// No registry entry exists under the given id (unknown or malformed
/// ids — a malformed id simply does not match any entry, so it reads
/// as "not found", never as a bad value).
/// </summary>
public sealed class WorkspaceNotFoundError : Exception
{
    public WorkspaceNotFoundError(string message) : base(message)
    {
    }
}
