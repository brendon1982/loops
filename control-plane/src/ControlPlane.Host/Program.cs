using ControlPlane.Application.Health;
using ControlPlane.Application.Workspaces;
using HealthClock = ControlPlane.Application.Health.IClock;
using RegistryClock = ControlPlane.Application.Workspaces.IClock;
using ControlPlane.Host.Endpoints;
using ControlPlane.Infrastructure;
using ControlPlane.Infrastructure.Locking;
using ControlPlane.Infrastructure.Workspaces;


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
DataDirLock dirLock;
try
{
    dirLock = new DataDirLock(dataDir ?? DefaultDataDir()).Acquire();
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
    _ => new SqliteWorkspaceRepository(dataDir ?? DefaultDataDir()));
builder.Services.AddSingleton<WorkspaceUseCases>();

var app = builder.Build();

app.MapGet("/api/health", (PingUseCase ping) => Results.Json(ping.Ping()));
app.MapWorkspaceEndpoints();
app.MapShellEndpoints(staticRoot);

Console.WriteLine($"RalphMan control plane (C#) serving on http://{host}:{port} "
    + $"(data dir: {dataDir ?? DefaultDataDir()})");

try
{
    app.Run();
}
finally
{
    dirLock.Dispose();
}
return 0;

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
