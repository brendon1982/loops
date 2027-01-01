using ControlPlane.Application.Health;
using ControlPlane.Application.Peers;
using ControlPlane.Application.Supervision;
using ControlPlane.Application.Workspaces;
using HealthClock = ControlPlane.Application.Health.IClock;
using RegistryClock = ControlPlane.Application.Workspaces.IClock;
using ControlPlane.Host.Cors;
using ControlPlane.Host.Endpoints;
using ControlPlane.Host.Execution;
using ControlPlane.Host.Logging;
using ControlPlane.Infrastructure;
using ControlPlane.Infrastructure.Locking;
using ControlPlane.Infrastructure.Peers;
using ControlPlane.Infrastructure.Supervision;
using ControlPlane.Infrastructure.Workspaces;
using Microsoft.Extensions.Logging;


// Composition root: parse CLI arguments, register services, map
// endpoints. The host translates between the wire and the application
// layer; it never makes domain decisions.
//
// The data-dir lock is acquired BEFORE the HTTP listener binds:
// exactly one control plane may operate on a data directory at a time
// (the same server.lock the workspace servers take), and a contended
// start exits 1 with the actionable message on stderr.

var host = ArgValue(args, "--host") ?? "127.0.0.1";
var port = int.Parse(ArgValue(args, "--port") ?? "8100");
var dataDir = ArgValue(args, "--data-dir");

// Static root resolution: CONTROL_PLANE_STATIC_ROOT wins; otherwise
// walk up from the executable's directory to the repo root (the build
// output sits under <repo>/control-plane/src/<project>/bin/<config>)
// and use <repo>/src/ralphman/static.
var staticRoot = ArgValue(args, "--static-root")
    ?? Environment.GetEnvironmentVariable("CONTROL_PLANE_STATIC_ROOT")
    ?? FindStaticRoot(AppContext.BaseDirectory);

if (staticRoot is null)
{
    Console.Error.WriteLine(
        "Static root not found: pass --static-root <dir> or set "
        + "CONTROL_PLANE_STATIC_ROOT to the repo's src/ralphman/static tree.");
    return 1;
}

// The data-dir lock first: a contended start never binds the port.
var resolvedDataDir = dataDir ?? DefaultDataDir();
DataDirLock dirLock;
try
{
    dirLock = new DataDirLock(resolvedDataDir).Acquire();
}
catch (DataDirLockedException exc)
{
    Console.Error.WriteLine(exc.Message);
    return 1;
}

var builder = WebApplication.CreateBuilder(args);
builder.WebHost.UseUrls($"http://{host}:{port}");
builder.Services.AddSingleton<HealthClock, SystemClock>();
builder.Services.AddSingleton<PingUseCase>();
builder.Services.AddSingleton<RegistryClock, UnixTimestampClock>();
builder.Services.AddSingleton<IIdGenerator, GuidIdGenerator>();
builder.Services.AddSingleton<IWorkspaceRepository>(
    _ => new SqliteWorkspaceRepository(resolvedDataDir));

// Instance supervision: the only spawn boundary is the spawner; the
// liveness probe, clock, sleeper, and log are all ports so tests
// inject fakes. The manager holds no persistent state — running-ness
// comes from the pid probe, so a control-plane restart reports
// externally started instances as unmanaged.
builder.Services.AddSingleton<ControlPlane.Application.Supervision.ILog>(sp =>
    new MicrosoftLogAdapter(sp.GetRequiredService<ILoggerFactory>()
        .CreateLogger("ControlPlane.Supervision")));
// Test-only seam: the contract suite boots the host with
// CONTROL_PLANE_STUB_SPAWN set so POST /start spawns a harmless stub
// instead of the workspace server. The env var is read by the host
// alone; nothing in production ever sets it.
var stubSpawn = Environment.GetEnvironmentVariable("CONTROL_PLANE_STUB_SPAWN");
builder.Services.AddSingleton<IProcessSpawner, DetachedProcessSpawner>();
builder.Services.AddSingleton<IProcessLivenessProbe, PidLivenessProbe>();
builder.Services.AddSingleton<IStopwatchClock, MonotonicStopwatchClock>();
builder.Services.AddSingleton<ISleeper, ThreadSleeper>();
builder.Services.AddSingleton(sp => new InstanceSupervisor(
    sp.GetRequiredService<IProcessSpawner>(),
    sp.GetRequiredService<IProcessLivenessProbe>(),
    sp.GetRequiredService<IStopwatchClock>(),
    sp.GetRequiredService<ISleeper>(),
    sp.GetRequiredService<ControlPlane.Application.Supervision.ILog>())
{
    // The bound address the launched instances get their
    // --control-plane-url from, and the control plane's own checkout
    // as the server.py fallback. Both are fixed at composition time.
    ControlPlaneBase = $"http://{host}:{port}",
    DefaultServerDirectory = FindServerDirectory(AppContext.BaseDirectory)
        ?? FindRepoRoot(AppContext.BaseDirectory)
        ?? AppContext.BaseDirectory,
    DataDir = resolvedDataDir,
    TestSpawnOverride = stubSpawn is null
        ? null
        : new StubSpawnAdapter(stubSpawn),
});
// The create-time defaults: the app-data root and the port probe are
// seams (tests inject fakes); the resolved values flow through the
// normal validation and are stored like any explicit value.
static ControlPlane.Application.Supervision.ILog SupervisionLog(IServiceProvider sp) =>
    sp.GetRequiredService<ControlPlane.Application.Supervision.ILog>();
builder.Services.AddSingleton(sp => new WorkspaceDefaults(
    new PlatformAppDataRoot(), new LoopbackPortProbe(SupervisionLog(sp))));
builder.Services.AddSingleton(sp => new WorkspaceUseCases(
    sp.GetRequiredService<IWorkspaceRepository>(),
    sp.GetRequiredService<IIdGenerator>(),
    sp.GetRequiredService<RegistryClock>(),
    sp.GetRequiredService<InstanceSupervisor>(),
    sp.GetRequiredService<WorkspaceDefaults>()));

// The peers back-channel: the in-memory bus (one channel per workspace
// id), the peer-list use case, and the drift check's existence seam.
builder.Services.AddSingleton<IPeersEventStream>(sp => new PeersEventBus(SupervisionLog(sp)));
builder.Services.AddSingleton(sp => new PeersUseCases(
    sp.GetRequiredService<WorkspaceUseCases>(),
    sp.GetRequiredService<InstanceSupervisor>(),
    sp.GetRequiredService<IPeersEventStream>(),
    SupervisionLog(sp)));
builder.Services.AddSingleton<IDirectoryExists, SystemDirectoryExists>();
builder.Services.AddSingleton<IHeartbeatClock, SystemHeartbeatClock>();
// The single seam through which endpoints invoke use cases: it owns
// the exception → status mapping in one global table.
builder.Services.AddSingleton(sp => new UseCaseExecutor(
    sp.GetRequiredService<ControlPlane.Application.Supervision.ILog>()));

// The single CORS policy (scoping rationale: CorsPolicy.cs): any
// origin, opted into per route with RequireCors. The identity
// route's "200 only" scoping rides on a response-start gate the
// route registers (CorsPolicy.ApplySuccessOnlyHeaders) — the
// middleware applies headers eagerly, on error statuses alike.
builder.Services.AddCors(options => options.AddPolicy(CorsPolicy.IdScopedRead, policy =>
    policy.AllowAnyOrigin()));

var app = builder.Build();

app.UseCors(CorsPolicy.IdScopedRead);

app.MapGet("/api/health", (PingUseCase ping) => Results.Json(ping.Ping()));
app.MapWorkspaceEndpoints();
app.MapSupervisionEndpoints();
app.MapBackchannelEndpoints();
app.MapShellEndpoints(staticRoot);

Console.WriteLine($"RalphMan control plane (C#) serving on http://{host}:{port} "
    + $"(data dir: {resolvedDataDir})");

try
{
    app.Run();
}
finally
{
    // Teardown order mirrors the Python plane: ask every launched
    // instance to stop (best-effort courtesy — they are detached
    // siblings), THEN release the data-dir lock.
    ShutdownInstancesAndRelease(app);
    dirLock.Dispose();
}
return 0;

static void ShutdownInstancesAndRelease(WebApplication app)
{
    // Open peers SSE streams exit promptly: the bus asks every held
    // stream to stop instead of letting it wait out the heartbeat.
    try
    {
        app.Services.GetRequiredService<IPeersEventStream>().RequestShutdown();
    }
    catch (Exception exc)
    {
        Console.Error.WriteLine(
            $"[control-plane] peers shutdown signal failed: {exc.Message}");
    }

    try
    {
        using var scope = app.Services.CreateScope();
        var supervisor = scope.ServiceProvider.GetRequiredService<InstanceSupervisor>();
        var workspaces = scope.ServiceProvider.GetRequiredService<WorkspaceUseCases>();
        supervisor.Shutdown(workspaces.List());
    }
    catch (Exception exc)
    {
        // Teardown must never raise: a failed stop is logged, never
        // fatal, and the lock release below always happens.
        Console.Error.WriteLine(
            $"[control-plane] instance shutdown during stop failed: {exc.Message}");
    }
}

static string? ArgValue(string[] args, string name)
{
    var index = Array.IndexOf(args, name);
    return index >= 0 && index + 1 < args.Length ? args[index + 1] : null;
}

// Mirrors the Python plane's default: ralphman/data under the package.
static string DefaultDataDir() =>
    Path.Combine(FindRepoRoot(AppContext.BaseDirectory) ?? AppContext.BaseDirectory,
        "src", "ralphman", "data");

static string? FindStaticRoot(string startDirectory)
{
    for (var directory = new DirectoryInfo(startDirectory);
         directory is not null;
         directory = directory.Parent)
    {
        var candidate = Path.Combine(directory.FullName, "src", "ralphman", "static");
        if (Directory.Exists(candidate))
        {
            return candidate;
        }
    }

    return null;
}

// The server.py the derived launch command falls back to when an
// entry declares no dist location: the control plane's own checkout —
// under the repo's src layout the server package lives at
// src/ralphman/ (the Python plane resolved it the same way, relative
// to its registry module).
static string? FindServerDirectory(string startDirectory)
{
    for (var directory = new DirectoryInfo(startDirectory);
         directory is not null;
         directory = directory.Parent)
    {
        var candidate = Path.Combine(directory.FullName, "src", "ralphman");
        if (Directory.Exists(candidate) && File.Exists(Path.Combine(candidate, "server.py")))
        {
            return candidate;
        }
    }

    return null;
}

static string? FindRepoRoot(string startDirectory)
{
    for (var directory = new DirectoryInfo(startDirectory);
         directory is not null;
         directory = directory.Parent)
    {
        if (Directory.Exists(Path.Combine(directory.FullName, "src", "ralphman")))
        {
            return directory.FullName;
        }
    }

    return null;
}

/// <summary>
/// Test-only spawner (set via <c>CONTROL_PLANE_STUB_SPAWN</c>): spawns
/// the configured stub executable with the derived argv appended
/// verbatim. The stub exits on stdin close (the host's redirected
/// pipe), so stop's graceful kill plus the pipe-close race is
/// deterministic enough for the contract flow without ever booting
/// a real workspace server.
/// </summary>
file sealed class StubSpawnAdapter : IProcessSpawner
{
    private readonly string _stubPath;

    public StubSpawnAdapter(string stubPath) => _stubPath = stubPath;

    public SupervisedProcess Spawn(IReadOnlyList<string> argv)
    {
        var startInfo = new System.Diagnostics.ProcessStartInfo(_stubPath)
        {
            UseShellExecute = false,
            RedirectStandardInput = true,
            RedirectStandardOutput = true,
            RedirectStandardError = true,
            CreateNoWindow = true,
        };
        if (OperatingSystem.IsWindows())
        {
            startInfo.CreateNewProcessGroup = true;
        }

        foreach (var argument in argv)
        {
            startInfo.ArgumentList.Add(argument);
        }

        var process = System.Diagnostics.Process.Start(startInfo)
            ?? throw new InvalidOperationException($"Failed to start stub: {_stubPath}");
        // Keep the stub alive until the host stops it: its exit path is
        // the redirected stdin pipe closing when the process dies.
        _ = process.StandardInput;
        return new SupervisedProcess(process.Id, new ProcessAdapter(process));
    }
}
