namespace ControlPlane.Application.Supervision;

/// <summary>
/// The launch refused because the instance is already running under
/// this control plane. Mapped to 409 with the message served verbatim
/// (the shape the Python manager's <c>RuntimeError</c> produces).
/// </summary>
public sealed class InstanceAlreadyRunningError : Exception
{
    public InstanceAlreadyRunningError(string message) : base(message)
    {
    }
}

/// <summary>
/// The delete refused because the entry's instance is running under
/// this control plane (the Python plane's delete gate: a workspace
/// this control plane is serving can never be forgotten out from under
/// it). Mapped to 409.
/// </summary>
public sealed class InstanceRunningDeleteRefusalError : Exception
{
    public InstanceRunningDeleteRefusalError(string message) : base(message)
    {
    }
}

