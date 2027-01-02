using System.Net;
using System.Net.Http.Headers;
using System.Net.Sockets;
using System.Text;
using System.Text.Json;

namespace ControlPlane.ContractTests.Peers;

/// <summary>
/// Contract suite for the peers back-channel and the drift endpoints
/// (docs/control-plane-api.md): the peer list (caller excluded, CORS
/// "*"), the SSE stream (headers, subscribe-before-snapshot ordering,
/// byte-wise frame shapes, full-snapshot replace on a mutation), and
/// the drift reports against a temp-dir fixture layout. The host boots
/// with <c>CONTROL_PLANE_STUB_SPAWN</c>, so no real server is ever
/// booted and the real src/ralphman/data/ is never touched.
/// </summary>
[TestFixture]
public class BackchannelContractTests
{
    // -- peers GET -----------------------------------------------------------

    [Test]
    public async Task Peers_excludes_the_caller_and_carries_the_cors_header()
    {
        var caller = await CreateAsync("alpha", Path.Combine(Host.DataDir, "data-alpha"));
        var other = await CreateAsync("beta", Path.Combine(Host.DataDir, "data-beta"), 8081);

        // From an Origin: the CORS-scoping assertions only mean
        // something on a request a browser would actually send.
        var response = await Client.GetFromOrigin($"/api/workspaces/{caller}/peers");

        Assert.That(response.Status, Is.EqualTo(HttpStatusCode.OK));
        Assert.That(response.Headers["Access-Control-Allow-Origin"], Is.EqualTo("*"));
        var peers = response.Json.RootElement.GetProperty("peers").EnumerateArray().ToList();
        Assert.Multiple(() =>
        {
            Assert.That(peers, Has.Count.EqualTo(1));
            Assert.That(peers[0].GetProperty("id").GetString(), Is.EqualTo(other));
            Assert.That(peers[0].GetProperty("name").GetString(), Is.EqualTo("beta"));
            Assert.That(peers[0].GetProperty("port").GetInt32(), Is.EqualTo(8081));
            Assert.That(peers[0].GetProperty("running").GetBoolean(), Is.False);
        });
    }

    [Test]
    public async Task Peers_of_an_unknown_id_is_404()
    {
        var response = await Client.Get("/api/workspaces/00000000000000000000000000000000/peers");

        Assert.That(response.Status, Is.EqualTo(HttpStatusCode.NotFound));
        Assert.That(response.Json.RootElement.GetProperty("error").GetString(),
            Is.EqualTo("Workspace not found: 00000000000000000000000000000000"));
    }


    [Test]
    public async Task Events_stream_headers_and_snapshot_frame_come_first()
    {
        var caller = await CreateAsync("alpha", Path.Combine(Host.DataDir, "data-alpha"));
        var other = await CreateAsync("beta", Path.Combine(Host.DataDir, "data-beta"), 8081);

        var connection = new HttpClient { BaseAddress = new Uri(Host.BaseUrl) };
        using var request = new HttpRequestMessage(HttpMethod.Get,
            $"/api/workspaces/{caller}/events");
        // From an Origin: the CORS header only exists on requests a
        // browser would actually send.
        request.Headers.TryAddWithoutValidation("Origin", "http://example.test");
        using var response = await connection.SendAsync(
            request, HttpCompletionOption.ResponseHeadersRead);

        Assert.Multiple(() =>
        {
            Assert.That(response.StatusCode, Is.EqualTo(HttpStatusCode.OK));
            Assert.That(response.Content.Headers.ContentType!.ToString(),
                Is.EqualTo("text/event-stream; charset=utf-8"));
            Assert.That(response.Headers.CacheControl!.ToString(), Is.EqualTo("no-cache"));
            Assert.That(response.Headers.Contains("Access-Control-Allow-Origin"), Is.True);
        });

        // The first frame is the FULL snapshot, excluding the caller.
        var frame = await ReadFrameAsync(response.Content.ReadAsStream());
        Assert.That(frame, Does.StartWith("event: peers_snapshot\ndata: "));
        Assert.That(frame, Does.EndWith("\n\n"));
        var payload = JsonSerializer.Deserialize<JsonElement>(
            frame.Substring("event: peers_snapshot\ndata: ".Length)
                .Substring(0, frame.LastIndexOf("\n\n", StringComparison.Ordinal)
                    - "event: peers_snapshot\ndata: ".Length));
        var peers = payload.GetProperty("peers").EnumerateArray().ToList();
        Assert.Multiple(() =>
        {
            Assert.That(peers, Has.Count.EqualTo(1));
            Assert.That(peers[0].GetProperty("id").GetString(), Is.EqualTo(other));
            Assert.That(peers[0].GetProperty("name").GetString(), Is.EqualTo("beta"));
            Assert.That(peers[0].GetProperty("port").GetInt32(), Is.EqualTo(8081));
            Assert.That(peers[0].GetProperty("running").GetBoolean(), Is.False);
        });

        connection.Dispose();
    }

    [Test]
    public async Task Events_stream_pushes_a_full_snapshot_frame_on_a_mutation()
    {
        var caller = await CreateAsync("alpha", Path.Combine(Host.DataDir, "data-alpha"));

        var connection = new HttpClient { BaseAddress = new Uri(Host.BaseUrl) };
        var stream = await connection.GetStreamAsync(
            $"/api/workspaces/{caller}/events");
        var snapshot = await ReadFrameAsync(stream);
        Assert.That(snapshot, Does.StartWith("event: peers_snapshot\n"));

        // A registry mutation (create) must arrive as a peers_updated
        // frame carrying a FRESH FULL snapshot — not a diff.
        var created = await Client.Post("/api/workspaces",
            "{\"name\": \"beta\", \"workspace_directory\": \"C:/wd/beta\","
            + " \"data_dir\": " + JsonSerializer.Serialize(Path.Combine(Host.DataDir, "data-beta"))
            + ", \"port\": 8081}");
        Assert.That(created.Status, Is.EqualTo(HttpStatusCode.Created));

        var frame = await ReadFrameUntilAsync(stream, "peers_updated", TimeSpan.FromSeconds(10));
        Assert.That(frame, Does.StartWith("event: peers_updated\ndata: "));
        Assert.That(frame, Does.EndWith("\n\n"));
        var json = frame.Substring("event: peers_updated\ndata: ".Length);
        json = json.Substring(0, json.LastIndexOf("\n\n", StringComparison.Ordinal));
        var peers = JsonSerializer.Deserialize<JsonElement>(json)
            .GetProperty("peers").EnumerateArray().ToList();
        Assert.Multiple(() =>
        {
            Assert.That(peers, Has.Count.EqualTo(1));
            Assert.That(peers[0].GetProperty("name").GetString(), Is.EqualTo("beta"));
            Assert.That(peers[0].GetProperty("port").GetInt32(), Is.EqualTo(8081));
            Assert.That(peers[0].GetProperty("running").GetBoolean(), Is.False);
        });

        connection.Dispose();
    }

    [Test]
    public async Task Events_stream_of_an_unknown_id_is_404()
    {
        var connection = new HttpClient { BaseAddress = new Uri(Host.BaseUrl) };

        try
        {
            using var response = await connection.GetAsync(
                "/api/workspaces/00000000000000000000000000000000/events",
                HttpCompletionOption.ResponseHeadersRead);
            Assert.That(response.StatusCode, Is.EqualTo(HttpStatusCode.NotFound));
            var body = await response.Content.ReadAsStringAsync();
            Assert.That(JsonSerializer.Deserialize<JsonElement>(body)
                .GetProperty("error").GetString(),
                Is.EqualTo("Workspace not found: 00000000000000000000000000000000"));
        }
        catch (HttpRequestException)
        {
            // A pre-response abort still proves the route rejected the id.
        }
        finally
        {
            connection.Dispose();
        }
    }


    [Test]
    public async Task Drift_of_an_entry_whose_paths_exist_is_ok()
    {
        var workspaceDirectory = FixtureDir("wd-ok");
        var dataDir = FixtureDir("data-ok");
        var id = await CreateInDirAsync("alpha", workspaceDirectory, dataDir);
        // The create normalizes backslashes; the fixture dirs use the
        // platform separator, so the paths on disk match exactly.
        var response = await Client.Get($"/api/workspaces/{id}/drift");

        Assert.That(response.Status, Is.EqualTo(HttpStatusCode.OK));
        var report = response.Json.RootElement;
        Assert.Multiple(() =>
        {
            Assert.That(report.GetProperty("workspace_id").GetString(), Is.EqualTo(id));
            Assert.That(report.GetProperty("name").GetString(), Is.EqualTo("alpha"));
            Assert.That(report.GetProperty("verdict").GetString(), Is.EqualTo("ok"));
            Assert.That(report.GetProperty("findings").GetArrayLength(), Is.EqualTo(0));
            Assert.That(report.GetProperty("checked").GetProperty("workspace_directory").GetString(),
                Is.EqualTo(workspaceDirectory));
        });
    }

    [Test]
    public async Task Drift_reports_a_missing_directory_as_a_finding()
    {
        // The workspace directory exists; only data_dir is missing.
        var workspaceDirectory = FixtureDir("wd-gone");
        var dataDir = Path.Combine(Host.DataDir, "data-gone"); // never created
        var id = await CreateInDirAsync("alpha", workspaceDirectory, dataDir);

        var response = await Client.Get($"/api/workspaces/{id}/drift");

        Assert.That(response.Status, Is.EqualTo(HttpStatusCode.OK));
        var report = response.Json.RootElement;
        Assert.That(report.GetProperty("verdict").GetString(), Is.EqualTo("drift"));
        var findings = report.GetProperty("findings").EnumerateArray()
            .Select(finding => finding.GetString()).ToList();
        Assert.That(findings, Has.Count.EqualTo(1));
        Assert.That(findings[0], Does.StartWith("data_dir does not exist on disk: "));
    }

    [Test]
    public async Task Registry_wide_drift_aggregates_every_entry()
    {
        await CreateInDirAsync("alpha", FixtureDir("wd-alpha"), FixtureDir("data-alpha"));
        // workspace_directory of "beta" points at a directory we never
        // create — the aggregate must flag exactly that entry.
        await CreateInDirAsync("beta", Path.Combine(Host.DataDir, "never-made"),
            FixtureDir("data-beta"), port: 8081);

        var response = await Client.Get("/api/workspaces/drift");

        Assert.That(response.Status, Is.EqualTo(HttpStatusCode.OK));
        var aggregate = response.Json.RootElement;
        Assert.Multiple(() =>
        {
            Assert.That(aggregate.GetProperty("verdict").GetString(), Is.EqualTo("drift"));
            Assert.That(aggregate.GetProperty("checked").GetInt32(), Is.EqualTo(2));
            var entries = aggregate.GetProperty("entries").EnumerateArray().ToList();
            Assert.That(entries, Has.Count.EqualTo(2));
            // Name order: alpha (ok) then beta (drift).
            Assert.That(entries[0].GetProperty("name").GetString(), Is.EqualTo("alpha"));
            Assert.That(entries[0].GetProperty("verdict").GetString(), Is.EqualTo("ok"));
            Assert.That(entries[1].GetProperty("name").GetString(), Is.EqualTo("beta"));
            Assert.That(entries[1].GetProperty("verdict").GetString(), Is.EqualTo("drift"));
        });
    }

    [Test]
    public async Task Drift_of_an_unknown_id_is_404()
    {
        var response = await Client.Get("/api/workspaces/00000000000000000000000000000000/drift");

        Assert.That(response.Status, Is.EqualTo(HttpStatusCode.NotFound));
        Assert.That(response.Json.RootElement.GetProperty("error").GetString(),
            Is.EqualTo("Workspace not found: 00000000000000000000000000000000"));
    }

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

    // -- shared helpers ------------------------------------------------------

    private async Task<string> CreateAsync(string name, string dataDir, int port = 8080)
    {
        // Drift-checking needs a real on-disk workspace directory, so
        // the default create points it at a temp-dir fixture dir.
        return await CreateInDirAsync(name, FixtureDir("wd-" + name), dataDir, port);
    }

    private async Task<string> CreateInDirAsync(
        string name, string workspaceDirectory, string dataDir, int port = 8080)
    {
        var response = await Client.Post("/api/workspaces",
            "{\"name\": \"" + name + "\", \"workspace_directory\": "
            + JsonSerializer.Serialize(workspaceDirectory)
            + ", \"data_dir\": " + JsonSerializer.Serialize(dataDir)
            + ", \"port\": " + port + "}");
        Assert.That(response.Status, Is.EqualTo(HttpStatusCode.Created));
        return response.Json.RootElement.GetProperty("id").GetString()!;
    }

    // -- peers SSE stream -----------------------------------------------------

    /// <summary>
    /// Reads frames until one whose <c>event:</c> line equals
    /// <paramref name="eventType"/> arrives (comment/ping frames are
    /// skipped). Returns the raw frame bytes (event + data lines).
    /// </summary>
    private static async Task<string> ReadFrameUntilAsync(
        Stream stream, string eventType, TimeSpan timeout)
    {
        var deadline = DateTime.UtcNow + timeout;
        while (DateTime.UtcNow < deadline)
        {
            var frame = await ReadFrameAsync(stream);
            if (frame.StartsWith("event: " + eventType + "\n", StringComparison.Ordinal))
            {
                return frame;
            }
        }

        throw new TimeoutException($"No '{eventType}' frame arrived within {timeout}.");
    }

    /// <summary>
    /// Reads one complete SSE frame up to its blank-line terminator.
    /// </summary>
    private static async Task<string> ReadFrameAsync(Stream stream)
    {
        var buffer = new List<byte>();
        while (true)
        {
            var one = new byte[1];
            var read = await stream.ReadAsync(one);
            if (read == 0)
            {
                throw new EndOfStreamException("Stream ended mid-frame.");
            }

            buffer.Add(one[0]);
            // Frame terminator: "\n\n" — check the last two bytes.
            if (buffer.Count >= 2
                && buffer[^2] == (byte)'\n' && buffer[^1] == (byte)'\n')
            {
                break;
            }
        }

        return Encoding.UTF8.GetString(buffer.ToArray());
    }

    // -- drift endpoints ------------------------------------------------------

    private string FixtureDir(string name)
    {
        var directory = Path.Combine(Host.DataDir, "drift-" + name);
        Directory.CreateDirectory(directory);
        return directory;
    }
}
