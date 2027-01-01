namespace ControlPlane.Application.Supervision;

/// <summary>
/// The narrow port the CRUD layer consults for the delete refusal:
/// whether one entry's instance is running under this control plane.
/// <see cref="InstanceSupervisor"/> implements it; tests inject a
/// scripted fake (no process is ever spawned for the check).
/// </summary>
public interface IInstanceRunningProbe
{
    bool IsRunning(string entryId);
}

/// <summary>
/// The log seam the supervision layer reports through: debug for
/// best-effort swallows (launcher-log write failures, probe oddities),
/// warning for escalated stops and teardown failures. Never changes
/// control flow — logging only (the repo's failure-logging
/// discipline). Implemented by the host's <see cref="ILogger"/>
/// adapter; tests inject a capturing fake.
/// </summary>
public interface ILog
{
    void Debug(string message, Exception? error = null);
    void Warning(string message, Exception? error = null);
}
