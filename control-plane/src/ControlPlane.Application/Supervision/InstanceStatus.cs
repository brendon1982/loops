namespace ControlPlane.Application.Supervision;

/// <summary>
/// One instance's status summary: identity, lifecycle state, whether
/// this control plane owns the process, and the last observed failure.
/// <c>managed</c> is true only when this control plane launched the
/// instance AND it is alive; a dead handle is reaped as a side effect
/// of the probe, so a reap never shows as managed-but-stopped.
/// The Host layer owns the shape it is served as.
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
    /// <summary>Whether the instance is up right now (the
    /// start-use-case success discriminator; not serialized).</summary>
    [System.Text.Json.Serialization.JsonIgnore]
    public bool Running => Status == "running";
}
