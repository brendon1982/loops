using System.Net;
using System.Text.Json;

namespace ControlPlane.ContractTests.Workspaces;

/// <summary>
/// Contract suite for the registry CRUD routes and the served shell
/// (docs/control-plane-api.md). Runs against the C# host by default;
/// setting CP_BASE_URL re-points every assertion at the Python plane
/// for parity runs. Data dir is always a fresh temp dir — never the
/// real src/ralphman/data/.
/// </summary>
[TestFixture]
public class RegistryContractTests
{
    [Test]
    public async Task List_empty_registry_returns_empty_array()
    {
        var response = await Client.Get("/api/workspaces");

        Assert.That(response.Status, Is.EqualTo(HttpStatusCode.OK));
        Assert.That(response.Json.RootElement.GetProperty("workspaces").GetArrayLength(), Is.EqualTo(0));
    }

    [Test]
    public async Task Create_stores_and_returns_the_full_row()
    {
        var response = await Client.Post("/api/workspaces",
            CreateBody("alpha", "C:/wd/alpha", "C:/data/alpha", 8080));

        Assert.That(response.Status, Is.EqualTo(HttpStatusCode.Created));
        var entry = response.Json.RootElement;
        Assert.That(entry.GetProperty("id").GetString(), Does.Match("^[0-9a-f]{32}$"));
        Assert.That(entry.GetProperty("name").GetString(), Is.EqualTo("alpha"));
        Assert.That(entry.GetProperty("workspace_directory").GetString(), Is.EqualTo("C:\\wd\\alpha"));
        Assert.That(entry.GetProperty("data_dir").GetString(), Is.EqualTo("C:\\data\\alpha"));
        Assert.That(entry.GetProperty("worktree_root").GetString(), Is.EqualTo(""));
        Assert.That(entry.GetProperty("dist_dir").GetString(), Is.EqualTo(""));
        Assert.That(entry.GetProperty("launch_command").GetString(), Is.EqualTo(""));
        Assert.That(entry.GetProperty("port").GetInt32(), Is.EqualTo(8080));
    }

    [Test]
    public async Task Get_by_id_returns_the_stored_entry()
    {
        var id = await CreateAsync("alpha", "C:/data/alpha");

        var response = await Client.Get($"/api/workspaces/{id}");

        Assert.That(response.Status, Is.EqualTo(HttpStatusCode.OK));
        Assert.That(response.Json.RootElement.GetProperty("name").GetString(), Is.EqualTo("alpha"));
    }

    [Test]
    public async Task Get_unknown_id_is_404_without_cors_header()
    {
        var response = await Client.Get("/api/workspaces/00000000000000000000000000000000");

        Assert.That(response.Status, Is.EqualTo(HttpStatusCode.NotFound));
        Assert.That(response.Json.RootElement.GetProperty("error").GetString(),
            Is.EqualTo("Workspace not found: 00000000000000000000000000000000"));
        Assert.That(response.Headers.Keys, Is.Empty, "CORS header belongs on success only");
    }

    [Test]
    public async Task Get_known_id_carries_the_cors_identity_header()
    {
        var id = await CreateAsync("alpha", "C:/data/alpha");

        // From an Origin: the header only exists on requests a browser
        // would actually send.
        var response = await Client.GetFromOrigin($"/api/workspaces/{id}");

        Assert.That(response.Status, Is.EqualTo(HttpStatusCode.OK));
        Assert.That(response.Headers, Contains.Key("Access-Control-Allow-Origin"));
        Assert.That(response.Headers["Access-Control-Allow-Origin"], Is.EqualTo("*"));
    }

    [Test]
    public async Task Duplicate_name_409_carries_no_cors_header()
    {
        await CreateAsync("alpha", "C:/data/alpha");

        var response = await Client.Post("/api/workspaces",
            CreateBody("ALPHA", "C:/wd/beta", "C:/data/beta", 8081));

        Assert.That(response.Status, Is.EqualTo(HttpStatusCode.Conflict));
        Assert.That(response.Headers.Keys, Is.Empty, "CORS belongs on success only");
    }

    [Test]
    public async Task Non_scoped_routes_carry_no_cors_header()
    {
        // The policy is opted into exactly the three id-scoped reads;
        // every other route stays header-free (the contract doc's CORS
        // scoping). Probed on 200s and on errors alike — both planes,
        // so the route set stays the routes both serve.
        var id = await CreateAsync("alpha", "C:/data/alpha");

        var probes = new List<(HttpStatusCode status, ControlPlaneClient.Response response)>
        {
            (HttpStatusCode.OK, await Client.Get("/api/workspaces")),
            (HttpStatusCode.OK, await Client.Get($"/api/workspaces/{id}/drift")),
            (HttpStatusCode.OK, await Client.Get("/api/workspaces/drift")),
            (HttpStatusCode.OK, await Client.Get($"/api/workspaces/{id}/status")),
            (HttpStatusCode.NotFound, await Client.Get("/api/workspaces/nope/status")),
            (HttpStatusCode.NotFound, await Client.Delete($"/api/workspaces/nope")),
        };

        Assert.Multiple(() =>
        {
            foreach (var (expected, response) in probes)
            {
                Assert.That(response.Status, Is.EqualTo(expected));
                Assert.That(response.Headers.Keys, Is.Empty,
                    $"no CORS header outside the scoped reads: {response.Status} {response.Body}");
            }
        });
    }

    [Test]
    public async Task Duplicate_name_is_409_case_insensitively()
    {
        await CreateAsync("alpha", "C:/data/alpha");

        var response = await Client.Post("/api/workspaces",
            CreateBody("ALPHA", "C:/wd/beta", "C:/data/beta", 8081));

        Assert.That(response.Status, Is.EqualTo(HttpStatusCode.Conflict));
        Assert.That(response.Json.RootElement.GetProperty("error").GetString(),
            Is.EqualTo("A workspace named 'ALPHA' already exists."));
    }

    [Test]
    public async Task Duplicate_data_dir_is_409()
    {
        await CreateAsync("alpha", "C:/data/shared");

        var response = await Client.Post("/api/workspaces",
            CreateBody("beta", "C:/wd/beta", "C:/data/shared", 8081));

        Assert.That(response.Status, Is.EqualTo(HttpStatusCode.Conflict));
        Assert.That(response.Json.RootElement.GetProperty("error").GetString(),
            Is.EqualTo("Another workspace already uses the data dir: C:\\data\\shared"));
    }

    [Test]
    public async Task Relative_workspace_directory_is_400()
    {
        var response = await Client.Post("/api/workspaces",
            CreateBody("alpha", "relative/path", "C:/data/alpha"));

        Assert.That(response.Status, Is.EqualTo(HttpStatusCode.BadRequest));
        Assert.That(response.Json.RootElement.GetProperty("error").GetString(),
            Is.EqualTo("workspace_directory must be an absolute path, got: relative/path"));
    }

    [Test]
    public async Task Out_of_range_port_is_400()
    {
        var response = await Client.Post("/api/workspaces",
            CreateBody("alpha", "C:/wd/alpha", "C:/data/alpha", 99999));

        Assert.That(response.Status, Is.EqualTo(HttpStatusCode.BadRequest));
        Assert.That(response.Json.RootElement.GetProperty("error").GetString(),
            Is.EqualTo("port must be between 1 and 65535."));
    }

    [Test]
    public async Task Unknown_field_is_rejected_with_the_allowed_list()
    {
        var response = await Client.Post("/api/workspaces",
            CreateBody("alpha", "C:/wd/alpha", "C:/data/alpha", extra: "\"zz\": 1"));

        Assert.That(response.Status, Is.EqualTo(HttpStatusCode.BadRequest));
        Assert.That(response.Json.RootElement.GetProperty("error").GetString(),
            Is.EqualTo("Unknown field(s): zz. Allowed: name, workspace_directory, "
                + "data_dir, worktree_root, dist_dir, launch_command, port."));
    }

    [Test]
    public async Task Update_merges_partial_fields_and_empty_string_resets()
    {
        var id = await CreateAsync("alpha", "C:/data/alpha");
        await Client.Put($"/api/workspaces/{id}",
            "{\"worktree_root\": \"C:/wt/main\"}");

        var setResponse = await Client.Get($"/api/workspaces/{id}");
        Assert.That(setResponse.Json.RootElement.GetProperty("worktree_root").GetString(),
            Is.EqualTo("C:\\wt\\main"));

        var resetResponse = await Client.Put($"/api/workspaces/{id}",
            "{\"worktree_root\": \"\", \"name\": \"alpha2\"}");
        var entry = resetResponse.Json.RootElement;
        Assert.That(resetResponse.Status, Is.EqualTo(HttpStatusCode.OK));
        Assert.That(entry.GetProperty("name").GetString(), Is.EqualTo("alpha2"));
        Assert.That(entry.GetProperty("worktree_root").GetString(), Is.EqualTo(""));
        // Untouched fields survive the merge.
        Assert.That(entry.GetProperty("data_dir").GetString(), Is.EqualTo("C:\\data\\alpha"));
    }

    [Test]
    public async Task Delete_removes_the_entry_and_unknown_delete_is_404()
    {
        var id = await CreateAsync("alpha", "C:/data/alpha");

        var deleteResponse = await Client.Delete($"/api/workspaces/{id}");
        Assert.That(deleteResponse.Status, Is.EqualTo(HttpStatusCode.OK));

        var getResponse = await Client.Get($"/api/workspaces/{id}");
        Assert.That(getResponse.Status, Is.EqualTo(HttpStatusCode.NotFound));

        var unknownResponse = await Client.Delete($"/api/workspaces/{id}");
        Assert.That(unknownResponse.Status, Is.EqualTo(HttpStatusCode.NotFound));
    }

    [Test]
    public async Task Shell_is_served_at_root_and_index_html()
    {
        var root = await Client.Get("/");
        var index = await Client.Get("/index.html");

        Assert.That(root.Status, Is.EqualTo(HttpStatusCode.OK));
        Assert.That(root.Body, Does.Contain("<!DOCTYPE html>"));
        Assert.That(root.Body, Does.Not.Contain("<!-- partial:"),
            "Every partial marker must be substituted, none left raw");
        Assert.That(index.Status, Is.EqualTo(HttpStatusCode.OK));
        Assert.That(index.Body, Is.EqualTo(root.Body));
    }

    private ControlPlaneHostFixture Host { get; } = new();

    // Lazy: BaseUrl is only resolved after SetUpAsync boots the host.
    private ControlPlaneClient Client { get; set; } = null!;

    // The per-test [SetUp]/[TearDown] here is the sanctioned
    // cross-cutting case: booting a host PROCESS is not per-test SUT
    // state (the fixture builder owns it; an async-booted process
    // cannot be safely disposed by `using` at every call site). Zero
    // shared state: every test gets a fresh host + fresh temp data dir.
    [SetUp]
    public async Task StartHost()
    {
        await Host.SetUpAsync();
        Client = new ControlPlaneClient(Host.BaseUrl);
    }

    [TearDown]
    public Task StopHost() => Host.TearDownAsync();

    private static string CreateBody(
        string name, string workspaceDirectory, string dataDir,
        int? port = 8080, string? extra = null)
    {
        var fields = new List<string>
        {
            $"\"name\": {JsonSerializer.Serialize(name)}",
            $"\"workspace_directory\": {JsonSerializer.Serialize(workspaceDirectory)}",
            $"\"data_dir\": {JsonSerializer.Serialize(dataDir)}",
        };
        if (port is not null)
        {
            fields.Add($"\"port\": {port.Value}");
        }
        if (extra is not null)
        {
            fields.Add(extra);
        }

        return "{" + string.Join(", ", fields) + "}";
    }

    private async Task<string> CreateAsync(string name, string dataDir, int? port = 8080)
    {
        var response = await Client.Post("/api/workspaces",
            CreateBody(name, "C:/wd/" + name, dataDir, port));
        Assert.That(response.Status, Is.EqualTo(HttpStatusCode.Created));
        return response.Json.RootElement.GetProperty("id").GetString()!;
    }

}
