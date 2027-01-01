using System.Net;
using System.Text.Json;
using ControlPlane.Application.Supervision;

namespace ControlPlane.ContractTests;

/// <summary>
/// Contract suite for the instance supervision routes
/// (docs/control-plane-api.md): start → status running → stop →
/// status stopped over real HTTP, the aggregate status endpoint, the
/// 409 refusals, and the delete-while-running gate. The host boots
/// with <c>CONTROL_PLANE_STUB_SPAWN</c> (a stub stand-in for the
/// workspace server), so a real server is never booted and the real
/// src/ralphman/data/ is never touched — the data dir is a fresh
/// temp dir per fixture.
/// </summary>
[TestFixture]
public class SupervisionContractTests
{
    private ControlPlaneHostFixture Host { get; } = new();

    // Lazy: BaseUrl is only resolved after SetUpAsync boots the host.
    private ControlPlaneClient Client { get; set; } = null!;

    [SetUp]
    public async Task StartHost()
    {
        await Host.SetUpAsync();
        Client = new ControlPlaneClient(Host.BaseUrl);
    }

    [TearDown]
    public Task StopHost() => Host.TearDownAsync();

    // -- domain-shaped test data ---------------------------------------------

    private record StubEntry(
        string Id, string DataDir, string StubPath, string LogPath, string Name)
    {
        public string StartPath => $"/api/workspaces/{Id}/start";
        public string StopPath => $"/api/workspaces/{Id}/stop";
        public string StatusPath => $"/api/workspaces/{Id}/status";
        public string DeletePath => $"/api/workspaces/{Id}";
    }

    private async Task<StubEntry> StubbedEntryAsync(string name = "alpha")
    {
        var dataDir = Path.Combine(Host.DataDir, "data-" + name);
        // launch_command carries the stub on the Python parity target
        // (empty elsewhere — the C# host stubs through its own seam).
        var response = await Client.Post("/api/workspaces",
            "{\"name\": \"" + name + "\", \"workspace_directory\": \"C:/wd/" + name
            + "\", \"data_dir\": " + JsonSerializer.Serialize(dataDir)
            + ", \"port\": 8080"
            + (Host.StubLaunchCommand.Length > 0
                ? ", \"launch_command\": "
                  + JsonSerializer.Serialize(Host.StubLaunchCommand)
                : string.Empty)
            + "}");
        Assert.That(response.Status, Is.EqualTo(HttpStatusCode.Created));
        var id = response.Json.RootElement.GetProperty("id").GetString()!;
        return new StubEntry(id, dataDir, Host.StubSpawnPath,
            Path.Combine(Host.DataDir, name + "-launch.log"), name);
    }

    /// <summary>
    /// Starts the entry and asserts the 200 running payload: the exact
    /// status shape with a real stub pid attached.
    /// </summary>
    private async Task<ControlPlaneClient.Response> StartAssertedAsync(StubEntry entry)
    {
        var response = await Client.Post(entry.StartPath, "{}");
        Assert.That(response.Status, Is.EqualTo(HttpStatusCode.OK));
        AssertPayloadRunning(response.Json.RootElement, entry);
        return response;
    }

    private static void AssertPayloadRunning(JsonElement payload, StubEntry entry)
    {
        Assert.Multiple(() =>
        {
            Assert.That(payload.GetProperty("workspace_id").GetString(), Is.EqualTo(entry.Id));
            Assert.That(payload.GetProperty("name").GetString(), Is.EqualTo(entry.Name));
            Assert.That(payload.GetProperty("status").GetString(), Is.EqualTo("running"));
            Assert.That(payload.GetProperty("managed").GetBoolean(), Is.True);
            Assert.That(payload.GetProperty("pid").ValueKind, Is.EqualTo(JsonValueKind.Number));
            Assert.That(payload.GetProperty("port").GetInt32(), Is.EqualTo(8080));
            Assert.That(payload.GetProperty("last_error").ValueKind, Is.EqualTo(JsonValueKind.Null));
        });
    }

    private static void AssertPayloadStopped(JsonElement payload, StubEntry entry)
    {
        Assert.Multiple(() =>
        {
            Assert.That(payload.GetProperty("workspace_id").GetString(), Is.EqualTo(entry.Id));
            Assert.That(payload.GetProperty("name").GetString(), Is.EqualTo(entry.Name));
            Assert.That(payload.GetProperty("status").GetString(), Is.EqualTo("stopped"));
            Assert.That(payload.GetProperty("managed").GetBoolean(), Is.False);
            Assert.That(payload.GetProperty("pid").ValueKind, Is.EqualTo(JsonValueKind.Null));
            Assert.That(payload.GetProperty("last_error").ValueKind, Is.EqualTo(JsonValueKind.Null));
        });
    }

    // -- the contract flow ---------------------------------------------------

    [Test]
    public async Task Start_reports_running_then_stop_reports_stopped_over_http()
    {
        var entry = await StubbedEntryAsync();

        await StartAssertedAsync(entry);

        var stop = await Client.Post(entry.StopPath, "{}");
        Assert.That(stop.Status, Is.EqualTo(HttpStatusCode.OK));
        AssertPayloadStopped(stop.Json.RootElement, entry);

        var status = await Client.Get(entry.StatusPath);
        Assert.That(status.Status, Is.EqualTo(HttpStatusCode.OK));
        AssertPayloadStopped(status.Json.RootElement, entry);
    }

    [Test]
    public async Task Status_of_a_never_started_entry_is_stopped()
    {
        var entry = await StubbedEntryAsync();

        var response = await Client.Get(entry.StatusPath);

        Assert.That(response.Status, Is.EqualTo(HttpStatusCode.OK));
        AssertPayloadStopped(response.Json.RootElement, entry);
    }

    [Test]
    public async Task Status_of_an_unknown_entry_is_404()
    {
        var response = await Client.Get("/api/workspaces/00000000000000000000000000000000/status");

        Assert.That(response.Status, Is.EqualTo(HttpStatusCode.NotFound));
        Assert.That(response.Json.RootElement.GetProperty("error").GetString(),
            Is.EqualTo("Workspace not found: 00000000000000000000000000000000"));
    }

    [Test]
    public async Task Double_start_is_409_with_the_running_payload_shape()
    {
        var entry = await StubbedEntryAsync();
        await StartAssertedAsync(entry);

        var response = await Client.Post(entry.StartPath, "{}");

        Assert.That(response.Status, Is.EqualTo(HttpStatusCode.Conflict));
        Assert.That(response.Json.RootElement.GetProperty("error").GetString(),
            Does.StartWith($"Instance '{entry.Name}' is already running (pid "));
    }

    [Test]
    public async Task Stop_of_a_stopped_entry_is_a_stopped_payload_no_op()
    {
        var entry = await StubbedEntryAsync();

        var response = await Client.Post(entry.StopPath, "{}");

        Assert.That(response.Status, Is.EqualTo(HttpStatusCode.OK));
        AssertPayloadStopped(response.Json.RootElement, entry);
    }

    [Test]
    public async Task Delete_is_409_while_the_instance_is_running_and_ok_after_stop()
    {
        var entry = await StubbedEntryAsync();
        await StartAssertedAsync(entry);

        var refused = await Client.Delete(entry.DeletePath);
        Assert.That(refused.Status, Is.EqualTo(HttpStatusCode.Conflict));
        Assert.That(refused.Json.RootElement.GetProperty("error").GetString(),
            Does.Contain($"Cannot delete workspace '{entry.Name}'"));

        var stop = await Client.Post(entry.StopPath, "{}");
        Assert.That(stop.Status, Is.EqualTo(HttpStatusCode.OK));
        AssertPayloadStopped(stop.Json.RootElement, entry);

        var deleted = await Client.Delete(entry.DeletePath);
        Assert.That(deleted.Status, Is.EqualTo(HttpStatusCode.OK));
    }

    [Test]
    public async Task Aggregate_lists_every_entry_in_store_order()
    {
        var first = await StubbedEntryAsync("alpha");
        var second = await StubbedEntryAsync("beta");
        await StartAssertedAsync(first);

        var response = await Client.Get("/api/workspaces-status");

        Assert.That(response.Status, Is.EqualTo(HttpStatusCode.OK));
        var statuses = response.Json.RootElement.GetProperty("statuses").EnumerateArray().ToList();
        Assert.Multiple(() =>
        {
            Assert.That(statuses, Has.Count.EqualTo(2));
            Assert.That(statuses[0].GetProperty("workspace_id").GetString(), Is.EqualTo(first.Id));
            Assert.That(statuses[0].GetProperty("status").GetString(), Is.EqualTo("running"));
            Assert.That(statuses[1].GetProperty("workspace_id").GetString(), Is.EqualTo(second.Id));
            Assert.That(statuses[1].GetProperty("status").GetString(), Is.EqualTo("stopped"));
        });
    }

    [Test]
    public async Task Launcher_log_carries_the_python_evidence_lines()
    {
        var entry = await StubbedEntryAsync();
        var started = await StartAssertedAsync(entry);
        var pid = started.Json.RootElement.GetProperty("pid").GetInt32();

        await Client.Post(entry.StopPath, "{}");

        var lines = await File.ReadAllLinesAsync(entry.LogPath);
        Assert.Multiple(() =>
        {
            Assert.That(lines[0], Does.Match(@"^\[\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}\] launching: "));
            // The pid evidence rides the same "launching:" prefix (the
            // plane records it as a one-element argv line).
            Assert.That(lines[1], Does.Match(@"^\[\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}\] launching: pid=" + pid + "$"));
            Assert.That(lines[2], Does.Match(@"^\[\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}\] stop requested \(pid=" + pid + @"\)"));
            Assert.That(lines[3], Does.Match(@"^\[\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}\] server exited with code \S+$"));
        });
    }
}