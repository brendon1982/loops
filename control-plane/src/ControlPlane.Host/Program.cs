using ControlPlane.Application.Health;
using ControlPlane.Application.Peers;
using ControlPlane.Application.Supervision;
using ControlPlane.Application.Workspaces;
using ControlPlane.Host.Cors;
using ControlPlane.Host.Endpoints;
using ControlPlane.Host.Json;
using ControlPlane.Host.Registration;
using ControlPlane.Infrastructure.Locking;
using Microsoft.Extensions.DependencyInjection;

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
// walk up from the executable's directory to a directory that holds
// the static tree, in either layout: the checkout (<repo>/src/ralphman/
// static) or the distribution (dist/ralphman/static, flat). The build
// output sits under <repo>/control-plane/src/<project>/bin/<config>,
// so the walk-up reaches the repo root in the checkout case.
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

// One global snake_case JSON configuration for every route's results
// (the wire casing the Python payloads set; see ControlPlaneJson).
ControlPlaneJson.Configure(builder);

builder.Services.AddHostServices();
builder.Services.AddHealthPing();
builder.Services.AddWorkspaceRegistry(resolvedDataDir);
builder.Services.AddSupervisionAndPeers(
    controlPlaneBase: $"http://{host}:{port}",
    serverDirectory: FindServerDirectory(AppContext.BaseDirectory)
        ?? FindRepoRoot(AppContext.BaseDirectory)
        ?? AppContext.BaseDirectory,
    dataDir: resolvedDataDir);

var app = builder.Build();

app.UseCors(CorsPolicy.IdScopedRead);

// The ping use case stays synchronous by design: a pure in-memory
// clock read with no awaitable work, so there is no cancellation
// boundary to flow into.
app.MapGet("/api/health", (PingUseCase ping) => Results.Json(ping.Ping()));
app.MapWorkspaceEndpoints();
app.MapSupervisionEndpoints();
app.MapBackchannelEndpoints();
app.MapShellEndpoints(staticRoot);

Console.WriteLine($"RalphMan control plane (C#) serving on http://{host}:{port} "
    + $"(data dir: {resolvedDataDir})");

// Host lifetime: the instance teardown runs on the ApplicationStopping
// hook (the host's shutdown token flows into the grace waits) and is
// JOINED on ApplicationStopped — the hook itself stays fast, so the
// stop request goes out immediately and every launched instance has
// stopped before the data-dir lock is released. Each stop is bounded
// by its grace period, so the join cannot hang; a cancelled wait
// surfaces as the stop's cancellation, which the teardown swallows
// per-instance (teardown never raises).
//
// The stopping hook produces the teardown task and hands it to the
// completion source — captured once, at the point of production.
// ASP.NET guarantees ApplicationStopping completes before
// ApplicationStopped fires, so the source is always set by the time
// the stopped hook awaits it.
using var stoppingCts = new CancellationTokenSource();
var teardownArrived = new TaskCompletionSource<Task>(
    TaskCreationOptions.RunContinuationsAsynchronously);
app.Lifetime.ApplicationStopping.Register(() =>
    teardownArrived.SetResult(TeardownInstancesAsync(app, stoppingCts.Token)));
app.Lifetime.ApplicationStopped.Register(() =>
    JoinTeardownAsync(teardownArrived.Task).GetAwaiter().GetResult());

await app.RunAsync();

dirLock.Dispose();
return 0;

static async Task TeardownInstancesAsync(WebApplication app, CancellationToken cancellationToken)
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
        await supervisor.ShutdownAsync(await workspaces.List(), cancellationToken);
    }
    catch (Exception exc)
    {
        // Teardown must never raise: a failed stop is logged, never
        // fatal, and the lock release below always happens.
        Console.Error.WriteLine(
            $"[control-plane] instance shutdown during stop failed: {exc.Message}");
    }
}

// Joins the teardown task the stopping hook captured. A failed
// teardown is logged, never fatal, and the lock release below always
// happens.
static async Task JoinTeardownAsync(Task teardown)
{
    try
    {
        await teardown;
    }
    catch (Exception exc)
    {
        Console.Error.WriteLine(
            $"[control-plane] instance shutdown join failed: {exc.Message}");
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
        // Checkout layout: <repo>/src/ralphman/static.
        var checkout = Path.Combine(directory.FullName, "src", "ralphman", "static");
        if (Directory.Exists(checkout))
        {
            return checkout;
        }

        // Distribution layout: dist/ralphman/static (flat, no src/).
        var dist = Path.Combine(directory.FullName, "ralphman", "static");
        if (Directory.Exists(dist))
        {
            return dist;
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
        // Checkout layout: <repo>/src/ralphman/server.py.
        var checkout = Path.Combine(directory.FullName, "src", "ralphman");
        if (Directory.Exists(checkout) && File.Exists(Path.Combine(checkout, "server.py")))
        {
            return checkout;
        }

        // Distribution layout: dist/ralphman/server.py (flat, no src/).
        var dist = Path.Combine(directory.FullName, "ralphman");
        if (Directory.Exists(dist) && File.Exists(Path.Combine(dist, "server.py")))
        {
            return dist;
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