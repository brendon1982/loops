using System.Net;
using System.Net.Sockets;
using ControlPlane.Application.Peers;
using ControlPlane.Application.Supervision;

namespace ControlPlane.Infrastructure.Peers;

/// <summary>
/// The real path-existence predicate for the drift check: whether the
/// declared path exists as a directory. Unit tests inject a scripted
/// <see cref="IDirectoryExists"/> and never touch the real filesystem
/// outside their temp dirs; this adapter is the production binding.
/// </summary>
public sealed class SystemDirectoryExists : IDirectoryExists
{
    public bool Exists(string path) => Directory.Exists(path);
}

/// <summary>
/// The platform's application-data root (the Python
/// <c>defaults.platform_app_data_root</c>): Windows <c>%APPDATA%</c>
/// (falling back to the user's home directory when the variable is
/// unset); macOS <c>~/Library/Application Support</c>; Linux (and
/// anything else) <c>~/.local/share</c>. The environment mapping is
/// injectable so tests never read the real profile.
/// </summary>
public sealed class PlatformAppDataRoot : IAppDataRootResolver
{
    private readonly Func<string?> _environment;
    private readonly string _home;

    public PlatformAppDataRoot(Func<string?>? environment = null, string? home = null)
    {
        _environment = environment ?? (() => Environment.GetEnvironmentVariable("APPDATA"));
        _home = home ?? Environment.GetFolderPath(Environment.SpecialFolder.UserProfile);
    }

    public string Resolve()
    {
        if (OperatingSystem.IsWindows())
        {
            return _environment() is { Length: > 0 } appData ? appData : _home;
        }

        if (OperatingSystem.IsMacOS())
        {
            return Path.Combine(_home, "Library", "Application Support");
        }

        return Path.Combine(_home, ".local", "share");
    }
}

/// <summary>
/// The real best-effort port probe (the Python
/// <c>defaults.probe_port_free</c>): attempts a <c>127.0.0.1</c> IPv4
/// TCP bind of the candidate port and closes the socket immediately
/// (no SO_REUSEADDR games, no holding it). Any bind failure —
/// privileged port, Hyper-V/WinNAT excluded range on Windows — means
/// "skip this port", logged at debug, never a hard error: the probe
/// never raises.
/// </summary>
public sealed class LoopbackPortProbe : IPortProbe
{
    private readonly ILog _log;

    public LoopbackPortProbe(ILog log) => _log = log;

    public bool IsFree(int port)
    {
        var socket = new Socket(AddressFamily.InterNetwork, SocketType.Stream, ProtocolType.Tcp);
        try
        {
            socket.Bind(new IPEndPoint(IPAddress.Loopback, port));
            return true;
        }
        catch (Exception exc) when (exc is SocketException || exc is ObjectDisposedException)
        {
            _log.Debug(exc, "Port probe failed for port {Port}; skipping", port);
            return false;
        }
        finally
        {
            try
            {
                socket.Dispose();
            }
            catch (Exception exc) when (exc is SocketException || exc is ObjectDisposedException)
            {
                _log.Debug(exc, "Closing probe socket for port {Port} failed", port);
            }
        }
    }
}