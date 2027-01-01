using ControlPlane.Application.Supervision;
using ControlPlane.Application.Workspaces;
using ControlPlane.Infrastructure.Workspaces;

namespace ControlPlane.UnitTests;

/// <summary>
/// The CRUD use cases against the real SQLite adapter on a temp data
/// dir: id/timestamp generation behind injected fakes, update merge
/// semantics (null = unchanged, "" = explicit reset), duplicate
/// detection on name and data dir, and delete forgetting the entry.
/// </summary>
[TestFixture]
public class WorkspaceUseCaseTests : RegistryTempDirFixture
{
    private const string AlphaDirectory = "C:/wd/alpha";
    private const string AlphaDataDir = "C:/data/alpha";

    /// <summary>Fixed-uuid4-hex fake: ids are deterministic per call.</summary>
    private sealed class FakeIdGenerator : IIdGenerator
    {
        private int _sequence;

        public string NewId() => _sequence++.ToString("x32");
    }

    private sealed class FakeRegistryClock : IClock
    {
        public double NowUnixSeconds { get; set; } = 1_700_000_000.5;
    }

    private WorkspaceUseCases UseCases { get; set; } = null!;

    // Wire-patch shorthands: the three-state markers mirror what the
    // host's body parser builds from the JSON document.
    private static StringField S(string? value) => StringField.Of(value);

    private static StringField NS => StringField.Omitted;

    private static LongField P(long? value) => LongField.Of(value);

    private FakeRegistryClock Clock { get; } = new();

    /// <summary>The running-instance probe the delete gate consults.</summary>
    private FakeRunningProbe Probe { get; } = new();

    /// <summary>
    /// Scripted running probe for the delete gate: "running" is a set
    /// the test drives directly — no process is ever spawned.
    /// </summary>
    private sealed class FakeRunningProbe : IInstanceRunningProbe
    {
        public HashSet<string> RunningIds { get; } = [];

        public bool IsRunning(string entryId) => RunningIds.Contains(entryId);
    }

    private WorkspaceUseCases BuildUseCases()
        => new(
            new SqliteWorkspaceRepository(DataDir), new FakeIdGenerator(), Clock, Probe);

    [SetUp]
    public void WireUseCases()
    {
        UseCases = BuildUseCases();
    }

    private static WorkspacePatch Alpha(
        string? worktreeRoot = null, string? distDir = null, long? port = 8080)
        => new(S("alpha"), S(AlphaDirectory), S(AlphaDataDir), S(worktreeRoot),
            S(distDir), NS, P(port));

    private WorkspaceEntry CreateAlpha() => UseCases.Create(Alpha());

    [Test]
    public void Create_stamps_id_and_timestamps_from_the_injected_ports()
    {
        var entry = CreateAlpha();

        Assert.That(entry.Id, Is.EqualTo("00000000000000000000000000000000"));
        Assert.That(entry.Created, Is.EqualTo(Clock.NowUnixSeconds));
        Assert.That(entry.Updated, Is.EqualTo(Clock.NowUnixSeconds));
    }

    [Test]
    public void List_is_ordered_by_name_case_insensitively()
    {
        UseCases.Create(new WorkspacePatch(S("beta"), S("C:/wd/beta"), S("C:/data/beta"), NS, NS, NS, P(8081)));
        CreateAlpha();
        UseCases.Create(new WorkspacePatch(S("Charlie"), S("C:/wd/charlie"), S("C:/data/charlie"), NS, NS, NS, P(8082)));

        var names = UseCases.List().Select(entry => entry.Name).ToList();

        Assert.That(names, Is.EqualTo(new[] { "alpha", "beta", "Charlie" }));
    }

    [Test]
    public void Get_by_id_returns_the_stored_entry()
    {
        var created = CreateAlpha();

        var fetched = UseCases.Get(created.Id);

        Assert.That(fetched.Name, Is.EqualTo("alpha"));
        Assert.That(fetched.WorkspaceDirectory, Does.EndWith("wd" + Path.DirectorySeparatorChar + "alpha"));
    }

    [Test]
    public void Get_unknown_id_is_not_found()
    {
        var error = Assert.Catch<WorkspaceNotFoundError>(
            () => UseCases.Get(new string('0', 32)));

        Assert.That(error, Is.Not.Null);
    }

    [Test]
    public void Duplicate_name_is_rejected_case_insensitively()
    {
        CreateAlpha();

        var error = Assert.Catch<DuplicateEntryError>(() =>
            UseCases.Create(new WorkspacePatch(S("ALPHA"), S("C:/wd/beta"), S("C:/data/beta"), NS, NS, NS, P(8081))));

        Assert.That(error, Is.Not.Null);
        Assert.That(error!.Message, Is.EqualTo("A workspace named 'ALPHA' already exists."));
    }

    [Test]
    public void Duplicate_data_dir_is_rejected()
    {
        CreateAlpha();

        var error = Assert.Catch<DuplicateEntryError>(() =>
            UseCases.Create(new WorkspacePatch(S("beta"), S("C:/wd/beta"), S(AlphaDataDir), NS, NS, NS, P(8081))));

        Assert.That(error, Is.Not.Null);
        // The collision message carries the normalized form (validated
        // fields), matching the Python plane's normpath'd rows.
        var normalizedDataDir = OperatingSystem.IsWindows() ? "C:\\data\\alpha" : AlphaDataDir;
        Assert.That(error!.Message, Is.EqualTo($"Another workspace already uses the data dir: {normalizedDataDir}"));
    }

    [Test]
    public void Update_merges_omitted_fields_and_empty_string_resets()
    {
        var created = CreateAlpha();
        UseCases.Update(created.Id,
            new WorkspacePatch(NS, NS, NS, S("C:/wt/main"), NS, NS, LongField.Omitted));

        var afterSet = UseCases.Get(created.Id);
        Assert.That(afterSet.WorktreeRoot, Is.Not.Empty);
        Assert.That(afterSet.Name, Is.EqualTo("alpha"));

        Clock.NowUnixSeconds += 10;
        var afterReset = UseCases.Update(created.Id,
            new WorkspacePatch(S("alpha2"), NS, NS, S(""), NS, NS, LongField.Omitted));

        Assert.That(afterReset.Name, Is.EqualTo("alpha2"));
        Assert.That(afterReset.WorktreeRoot, Is.EqualTo(""));
        Assert.That(afterReset.DataDir, Does.EndWith("data" + Path.DirectorySeparatorChar + "alpha"));
        Assert.That(afterReset.Created, Is.EqualTo(1_700_000_010.5 - 10),
            "created stays; updated advances");
        Assert.That(afterReset.Updated, Is.EqualTo(1_700_000_010.5));
    }

    [Test]
    public void Update_rename_onto_another_name_is_rejected()
    {
        CreateAlpha();
        var beta = UseCases.Create(
            new WorkspacePatch(S("beta"), S("C:/wd/beta"), S("C:/data/beta"), NS, NS, NS, P(8081)));

        var error = Assert.Catch<DuplicateEntryError>(() =>
            UseCases.Update(beta.Id,
                new WorkspacePatch(S("ALPHA"), NS, NS, NS, NS, NS, LongField.Omitted)));

        Assert.That(error, Is.Not.Null);
    }

    [Test]
    public void Update_keeping_its_own_name_is_not_a_duplicate()
    {
        var created = CreateAlpha();

        var updated = UseCases.Update(created.Id,
            new WorkspacePatch(S("alpha"), NS, NS, NS, NS, NS, LongField.Omitted));

        Assert.That(updated.Name, Is.EqualTo("alpha"));
    }

    [Test]
    public void Update_unknown_id_is_not_found()
    {
        var error = Assert.Catch<WorkspaceNotFoundError>(() =>
            UseCases.Update(new string('0', 32), Alpha()));

        Assert.That(error, Is.Not.Null);
    }

    [Test]
    public void Delete_forgets_the_entry_and_repeat_delete_is_not_found()
    {
        var created = CreateAlpha();

        UseCases.Delete(created.Id);

        Assert.That(UseCases.List(), Is.Empty);
        Assert.Catch<WorkspaceNotFoundError>(() => UseCases.Delete(created.Id));
    }

    [Test]
    public void Delete_is_refused_while_the_instances_is_running_under_this_plane()
    {
        var created = CreateAlpha();
        Probe.RunningIds.Add(created.Id);

        var error = Assert.Catch<InstanceRunningDeleteRefusalError>(
            () => UseCases.Delete(created.Id));

        Assert.That(error, Is.Not.Null);
        Assert.That(error!.Message, Does.Contain("Cannot delete workspace 'alpha'"));
        Assert.That(error!.Message, Does.Contain("Stop it first."));
        // The refusal leaves the entry in place.
        Assert.That(UseCases.List(), Has.Count.EqualTo(1));
    }

    [Test]
    public void Delete_proceeds_once_the_instance_is_no_longer_running()
    {
        var created = CreateAlpha();
        Probe.RunningIds.Add(created.Id);
        Probe.RunningIds.Remove(created.Id);

        UseCases.Delete(created.Id);

        Assert.That(UseCases.List(), Is.Empty);
    }

    [Test]
    public void Malformed_id_is_not_found_before_any_lookup()
    {
        CreateAlpha();

        var error = Assert.Catch<WorkspaceNotFoundError>(() => UseCases.Get("bogus"));

        Assert.That(error, Is.Not.Null);
        Assert.That(error!.Message, Is.EqualTo("Workspace not found: bogus"));
    }
}