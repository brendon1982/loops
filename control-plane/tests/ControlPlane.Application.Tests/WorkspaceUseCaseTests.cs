using ControlPlane.Application.Supervision;
using ControlPlane.Application.Workspaces;
using ControlPlane.Kernel.TestHarnesses.Fixtures;

namespace ControlPlane.Application.Tests;

/// <summary>
/// The CRUD use cases against the real SQLite adapter on a temp data
/// dir (per-test fixture builder — see <see cref="RegistryFixture"/>):
/// id/timestamp generation behind injected fakes, update merge
/// semantics (null = unchanged, "" = explicit reset), duplicate
/// detection on name and data dir, and delete forgetting the entry.
/// </summary>
[TestFixture]
public class WorkspaceUseCaseTests
{
    private const string AlphaDataDir = "C:/data/alpha";

    // Wire-patch shorthands: the three-state markers mirror what the
    // host's body parser builds from the request body.
    private static StringField S(string? value) => StringField.Of(value);

    private static StringField NS => StringField.Omitted;

    private static LongField P(long? value) => LongField.Of(value);

    // -- named asserts ---------------------------------------------------------

    /// <summary>Asserts the action fails as a duplicate entry with the exact message.</summary>
    private static DuplicateEntryError AssertDuplicateName(TestDelegate action, string message)
    {
        var error = Assert.Catch<DuplicateEntryError>(action);
        Assert.That(error, Is.Not.Null);
        Assert.That(error!.Message, Is.EqualTo(message));
        return error!;
    }

    /// <summary>Asserts the action fails as a not-found with the exact message.</summary>
    private static WorkspaceNotFoundError AssertNotFound(TestDelegate action, string message)
    {
        var error = Assert.Catch<WorkspaceNotFoundError>(action);
        Assert.That(error, Is.Not.Null);
        Assert.That(error!.Message, Is.EqualTo(message));
        return error!;
    }

    // -- scenarios -------------------------------------------------------------

    [Test]
    public void Create_stamps_id_and_timestamps_from_the_injected_ports()
    {
        using var fx = RegistryFixture.Create();

        var entry = fx.CreateAlpha();

        Assert.That(entry.Id, Is.EqualTo("00000000000000000000000000000000"));
        Assert.That(entry.Created, Is.EqualTo(fx.Clock.NowUnixSeconds));
        Assert.That(entry.Updated, Is.EqualTo(fx.Clock.NowUnixSeconds));
    }

    [Test]
    public void List_is_ordered_by_name_case_insensitively()
    {
        using var fx = RegistryFixture.Create();
        fx.UseCases.Create(new WorkspacePatch(S("beta"), S("C:/wd/beta"), S("C:/data/beta"), NS, NS, NS, P(8081)));
        fx.CreateAlpha();
        fx.UseCases.Create(new WorkspacePatch(S("Charlie"), S("C:/wd/charlie"), S("C:/data/charlie"), NS, NS, NS, P(8082)));

        var names = fx.UseCases.List().Select(entry => entry.Name).ToList();

        Assert.That(names, Is.EqualTo(new[] { "alpha", "beta", "Charlie" }));
    }

    [Test]
    public void Get_by_id_returns_the_stored_entry()
    {
        using var fx = RegistryFixture.Create();
        var created = fx.CreateAlpha();

        var fetched = fx.UseCases.Get(created.Id);

        Assert.That(fetched.Name, Is.EqualTo("alpha"));
        Assert.That(fetched.WorkspaceDirectory, Does.EndWith("wd" + Path.DirectorySeparatorChar + "alpha"));
    }

    [Test]
    public void Get_unknown_id_is_not_found()
    {
        using var fx = RegistryFixture.Create();

        var error = Assert.Catch<WorkspaceNotFoundError>(
            () => fx.UseCases.Get(new string('0', 32)));

        Assert.That(error, Is.Not.Null);
    }

    [Test]
    public void Duplicate_name_is_rejected_case_insensitively()
    {
        using var fx = RegistryFixture.Create();
        fx.CreateAlpha();

        AssertDuplicateName(() => fx.UseCases.Create(
                new WorkspacePatch(S("ALPHA"), S("C:/wd/beta"), S("C:/data/beta"), NS, NS, NS, P(8081))),
            "A workspace named 'ALPHA' already exists.");
    }

    [Test]
    public void Duplicate_data_dir_is_rejected()
    {
        using var fx = RegistryFixture.Create();
        fx.CreateAlpha();

        // The collision message carries the normalized form (validated
        // fields), matching the Python plane's normpath'd rows.
        var normalizedDataDir = OperatingSystem.IsWindows() ? "C:\\data\\alpha" : AlphaDataDir;
        AssertDuplicateName(() => fx.UseCases.Create(
                new WorkspacePatch(S("beta"), S("C:/wd/beta"), S(AlphaDataDir), NS, NS, NS, P(8081))),
            $"Another workspace already uses the data dir: {normalizedDataDir}");
    }

    [Test]
    public void Update_merges_omitted_fields_and_empty_string_resets()
    {
        using var fx = RegistryFixture.Create();
        var created = fx.CreateAlpha();
        fx.UseCases.Update(created.Id,
            new WorkspacePatch(NS, NS, NS, S("C:/wt/main"), NS, NS, LongField.Omitted));

        var afterSet = fx.UseCases.Get(created.Id);
        Assert.That(afterSet.WorktreeRoot, Is.Not.Empty);
        Assert.That(afterSet.Name, Is.EqualTo("alpha"));

        fx.Clock.NowUnixSeconds += 10;
        var afterReset = fx.UseCases.Update(created.Id,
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
        using var fx = RegistryFixture.Create();
        fx.CreateAlpha();
        var beta = fx.UseCases.Create(
            new WorkspacePatch(S("beta"), S("C:/wd/beta"), S("C:/data/beta"), NS, NS, NS, P(8081)));

        Assert.Catch<DuplicateEntryError>(() => fx.UseCases.Update(beta.Id,
            new WorkspacePatch(S("ALPHA"), NS, NS, NS, NS, NS, LongField.Omitted)));
    }

    [Test]
    public void Update_keeping_its_own_name_is_not_a_duplicate()
    {
        using var fx = RegistryFixture.Create();
        var created = fx.CreateAlpha();

        var updated = fx.UseCases.Update(created.Id,
            new WorkspacePatch(S("alpha"), NS, NS, NS, NS, NS, LongField.Omitted));

        Assert.That(updated.Name, Is.EqualTo("alpha"));
    }

    [Test]
    public void Update_unknown_id_is_not_found()
    {
        using var fx = RegistryFixture.Create();

        Assert.Catch<WorkspaceNotFoundError>(() =>
            fx.UseCases.Update(new string('0', 32), fx.AlphaPatch()));
    }

    [Test]
    public void Delete_forgets_the_entry_and_repeat_delete_is_not_found()
    {
        using var fx = RegistryFixture.Create();
        var created = fx.CreateAlpha();

        fx.UseCases.Delete(created.Id);

        Assert.That(fx.UseCases.List(), Is.Empty);
        Assert.Catch<WorkspaceNotFoundError>(() => fx.UseCases.Delete(created.Id));
    }

    [Test]
    public void Delete_is_refused_while_the_instances_is_running_under_this_plane()
    {
        using var fx = RegistryFixture.Create();
        var created = fx.CreateAlpha();
        fx.RunningProbe.RunningIds.Add(created.Id);

        var error = Assert.Catch<InstanceRunningDeleteRefusalError>(
            () => fx.UseCases.Delete(created.Id));

        Assert.That(error, Is.Not.Null);
        Assert.That(error!.Message, Does.Contain("Cannot delete workspace 'alpha'"));
        Assert.That(error!.Message, Does.Contain("Stop it first."));
        // The refusal leaves the entry in place.
        Assert.That(fx.UseCases.List(), Has.Count.EqualTo(1));
    }

    [Test]
    public void Delete_proceeds_once_the_instance_is_no_longer_running()
    {
        using var fx = RegistryFixture.Create();
        var created = fx.CreateAlpha();
        fx.RunningProbe.RunningIds.Add(created.Id);
        fx.RunningProbe.RunningIds.Remove(created.Id);

        fx.UseCases.Delete(created.Id);

        Assert.That(fx.UseCases.List(), Is.Empty);
    }

    [Test]
    public void Malformed_id_is_not_found_before_any_lookup()
    {
        using var fx = RegistryFixture.Create();
        fx.CreateAlpha();

        AssertNotFound(() => fx.UseCases.Get("bogus"), "Workspace not found: bogus");
    }
}
