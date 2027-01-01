using ControlPlane.Application.Health;
using ControlPlane.Infrastructure;

// Composition root: parse CLI arguments, register services, map endpoints.
// The host translates between the wire and the application layer; it
// never makes domain decisions.

var host = args.FirstOrDefault(a => a == "--host") is { } hi ? args[Array.IndexOf(args, hi) + 1] : "127.0.0.1";
var port = args.FirstOrDefault(a => a == "--port") is { } pi ? int.Parse(args[Array.IndexOf(args, pi) + 1]) : 5099;
var dataDir = args.FirstOrDefault(a => a == "--data-dir") is { } di ? args[Array.IndexOf(args, di) + 1] : null;

var builder = WebApplication.CreateBuilder(args);

builder.WebHost.UseUrls($"http://{host}:{port}");

builder.Services.AddSingleton<IClock, SystemClock>();
builder.Services.AddSingleton<PingUseCase>();

var app = builder.Build();

app.MapGet("/api/health", (PingUseCase ping) => Results.Json(ping.Ping()));

if (dataDir is not null)
{
    // Later goals register data-dir-bound adapters (registry, chats).
    // The argument is accepted and logged now so the CLI contract is stable.
    app.Logger.LogInformation("Data dir: {DataDir}", dataDir);
}

app.Run();
