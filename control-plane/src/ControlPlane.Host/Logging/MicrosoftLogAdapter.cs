using ControlPlane.Application.Supervision;
using Microsoft.Extensions.Logging;

namespace ControlPlane.Host.Logging;

/// <summary>
/// The application log port over <see cref="ILogger"/>: debug and
/// warning map straight through (the exceptions travel as the
/// structured state, matching the Python <c>exc_info=True</c>
/// discipline).
/// </summary>
public sealed class MicrosoftLogAdapter : ILog
{
    private readonly ILogger _logger;

    public MicrosoftLogAdapter(ILogger logger)
    {
        _logger = logger;
    }

    public void Debug(string message, Exception? error = null) =>
        _logger.LogDebug(error, message);

    public void Warning(string message, Exception? error = null) =>
        _logger.LogWarning(error, message);
}
