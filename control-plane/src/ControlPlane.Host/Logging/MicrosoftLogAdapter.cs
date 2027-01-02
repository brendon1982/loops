using ControlPlane.Application.Supervision;
using Microsoft.Extensions.Logging;

namespace ControlPlane.Host.Logging;

/// <summary>
/// The application log port over <see cref="ILogger"/>: template and
/// arguments are forwarded as-is so the structured payload survives
/// into the logging pipeline, and the exception travels as the
/// structured state (matching the Python <c>exc_info=True</c>
/// discipline).
/// </summary>
public sealed class MicrosoftLogAdapter : ILog
{
    private readonly ILogger _logger;

    public MicrosoftLogAdapter(ILogger logger)
    {
        _logger = logger;
    }

    public void Debug(string messageTemplate, params object?[] args) =>
        _logger.LogDebug(messageTemplate, args);

    public void Debug(Exception error, string messageTemplate, params object?[] args) =>
        _logger.LogDebug(error, messageTemplate, args);

    public void Information(string messageTemplate, params object?[] args) =>
        _logger.LogInformation(messageTemplate, args);

    public void Warning(string messageTemplate, params object?[] args) =>
        _logger.LogWarning(messageTemplate, args);

    public void Warning(Exception error, string messageTemplate, params object?[] args) =>
        _logger.LogWarning(error, messageTemplate, args);
}
