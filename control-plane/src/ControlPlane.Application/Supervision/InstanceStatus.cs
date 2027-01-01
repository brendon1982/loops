namespace ControlPlane.Application.Supervision;

/// <summary>
/// One instance's status payload — the EXACT wire shape the Python
/// plane serves (snake_case keys, same value domain):
/// <c>{workspace_id, name, status, managed, pid, port, last_error}</c>.
/// <c>managed</c> is true only when this control plane launched the
/// instance AND it is alive; a dead handle is reaped as a side effect
/// of the probe, so a reap never shows as managed-but-stopped.
/// </summary>
public sealed record InstanceStatus(
    string WorkspaceId,
    string Name,
    string Status,
    bool Managed,
    int? Pid,
    long Port,
    string? LastError)
{
    /// <summary>Whether the instance is up (the start endpoint's
    /// 200-vs-500 discriminator; not serialized).</summary>
    [System.Text.Json.Serialization.JsonIgnore]
    public bool Running => Status == "running";
}
