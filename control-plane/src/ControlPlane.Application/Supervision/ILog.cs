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
///
/// Structured logging: call sites pass a message template with named
/// placeholders plus the values ({WorkspaceId}, {Port}, ...) — never a
/// pre-formatted string — so the host can forward the template and its
/// arguments into the logging pipeline, where aggregators can still
/// query on the individual fields. An exception travels through the
/// first-argument overload.
/// </summary>
public interface ILog
{
    void Debug(string messageTemplate, params object?[] args);

    void Debug(Exception error, string messageTemplate, params object?[] args);

    void Information(string messageTemplate, params object?[] args);

    void Warning(string messageTemplate, params object?[] args);

    void Warning(Exception error, string messageTemplate, params object?[] args);
}
