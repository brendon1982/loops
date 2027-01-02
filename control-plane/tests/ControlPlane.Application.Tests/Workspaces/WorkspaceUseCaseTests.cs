using ControlPlane.Application.Supervision;
using ControlPlane.Application.Workspaces;
using ControlPlane.Kernel.TestHarnesses.Clocks;
using ControlPlane.Kernel.TestHarnesses.Ports;
using ControlPlane.Kernel.TestHarnesses.Shell;
using ControlPlane.Kernel.TestHarnesses.Supervision;
using ControlPlane.Kernel.TestHarnesses.Testing;
using ControlPlane.Kernel.TestHarnesses.Workspaces;

namespace ControlPlane.Application.Tests.Workspaces;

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
    [Test]
    public async Task Create_stamps_id_and_timestamps_from_the_injected_ports()
    {
        using var fx = RegistryFixture.Create();

        var entry = await fx.CreateAlpha();

        Assert.That(entry.Id, Is.EqualTo("00000000000000000000000000000000"));
        Assert.That(entry.Created, Is.EqualTo(fx.Clock.NowUnixSeconds));
        Assert.That(entry.Updated, Is.EqualTo(fx.Clock.NowUnixSeconds));
    }

    [Test]
    public async Task List_is_ordered_by_name_case_insensitively()
    {
        using var fx = RegistryFixture.Create();
        await fx.UseCases.Create(WorkspacePatchBuilder.Create()
            .WithName("beta").WithWorkspaceDirectory("C:/wd/beta").WithDataDir("C:/data/beta").WithPort(8081).Build());
        await fx.CreateAlpha();
        await fx.UseCases.Create(WorkspacePatchBuilder.Create()
            .WithName("Charlie").WithWorkspaceDirectory("C:/wd/charlie").WithDataDir("C:/data/charlie").WithPort(8082).Build());

        var names = (await fx.UseCases.List()).Select(entry => entry.Name).ToList();

        Assert.That(names, Is.EqualTo(new[] { "alpha", "beta", "Charlie" }));
    }

    [Test]
    public async Task Get_by_id_returns_the_stored_entry()
    {
        using var fx = RegistryFixture.Create();
        var created = await fx.CreateAlpha();

        var fetched = await fx.UseCases.Get(created.Id);

        Assert.That(fetched.Name, Is.EqualTo("alpha"));
        Assert.That(fetched.WorkspaceDirectory, Does.EndWith("wd" + Path.DirectorySeparatorChar + "alpha"));
    }

    [Test]
    public async Task Get_unknown_id_is_not_found()
    {
        using var fx = RegistryFixture.Create();

        Assert.That(async () => await fx.UseCases.Get(new string('0', 32)),
            Throws.InstanceOf<WorkspaceNotFoundError>());
    }

    [Test]
    public async Task Duplicate_name_is_rejected_case_insensitively()
    {
        using var fx = RegistryFixture.Create();
        await fx.CreateAlpha();

        AssertDuplicateName(async () => await fx.UseCases.Create(WorkspacePatchBuilder.Create()
                .WithName("ALPHA").WithWorkspaceDirectory("C:/wd/beta").WithDataDir("C:/data/beta").WithPort(8081).Build()),
            "A workspace named 'ALPHA' already exists.");
    }

    [Test]
    public async Task Duplicate_data_dir_is_rejected()
    {
        using var fx = RegistryFixture.Create();
        await fx.CreateAlpha();

        // The collision message carries the normalized form (validated
        // fields), matching the Python plane's normpath'd rows.
        var normalizedDataDir = OperatingSystem.IsWindows() ? "C:\\data\\alpha" : AlphaDataDir;
        AssertDuplicateName(async () => await fx.UseCases.Create(WorkspacePatchBuilder.Create()
                .WithName("beta").WithWorkspaceDirectory("C:/wd/beta").WithDataDir(AlphaDataDir).WithPort(8081).Build()),
            $"Another workspace already uses the data dir: {normalizedDataDir}");
    }

    [Test]
    public async Task Update_merges_omitted_fields_and_empty_string_resets()
    {
        using var fx = RegistryFixture.Create();
        var created = await fx.CreateAlpha();
        await fx.UseCases.Update(created.Id, WorkspacePatchBuilder.Create()
            .WithWorktreeRoot("C:/wt/main").Build());

        var afterSet = await fx.UseCases.Get(created.Id);
        Assert.That(afterSet.WorktreeRoot, Is.Not.Empty);
        Assert.That(afterSet.Name, Is.EqualTo("alpha"));

        fx.Clock.Advance(TimeSpan.FromSeconds(10));
        var afterReset = await fx.UseCases.Update(created.Id, WorkspacePatchBuilder.Create()
            .WithName("alpha2").WithWorktreeRoot("").Build());

        Assert.That(afterReset.Name, Is.EqualTo("alpha2"));
        Assert.That(afterReset.WorktreeRoot, Is.EqualTo(""));
        Assert.That(afterReset.DataDir, Does.EndWith("data" + Path.DirectorySeparatorChar + "alpha"));
        var advanced = fx.Clock.NowUnixSeconds;
        Assert.That(afterReset.Created, Is.EqualTo(advanced - 10),
            "created stays; updated advances");
        Assert.That(afterReset.Updated, Is.EqualTo(advanced));
    }

    [Test]
    public async Task Update_rename_onto_another_name_is_rejected()
    {
        using var fx = RegistryFixture.Create();
        await fx.CreateAlpha();
        var beta = await fx.UseCases.Create(WorkspacePatchBuilder.Create()
            .WithName("beta").WithWorkspaceDirectory("C:/wd/beta").WithDataDir("C:/data/beta").WithPort(8081).Build());

        Assert.That(async () => await fx.UseCases.Update(beta.Id,
            WorkspacePatchBuilder.Create().WithName("ALPHA").Build()),
            Throws.InstanceOf<DuplicateEntryError>());
    }

    [Test]
    public async Task Update_keeping_its_own_name_is_not_a_duplicate()
    {
        using var fx = RegistryFixture.Create();
        var created = await fx.CreateAlpha();

        var updated = await fx.UseCases.Update(created.Id,
            WorkspacePatchBuilder.Create().WithName("alpha").Build());

        Assert.That(updated.Name, Is.EqualTo("alpha"));
    }

    [Test]
    public async Task Update_unknown_id_is_not_found()
    {
        using var fx = RegistryFixture.Create();

        Assert.That(async () => await fx.UseCases.Update(new string('0', 32), RegistryFixture.AlphaPatch),
            Throws.InstanceOf<WorkspaceNotFoundError>());
    }

    [Test]
    public async Task Delete_forgets_the_entry_and_repeat_delete_is_not_found()
    {
        using var fx = RegistryFixture.Create();
        var created = await fx.CreateAlpha();

        await fx.UseCases.Delete(created.Id);

        Assert.That(await fx.UseCases.List(), Is.Empty);
        Assert.That(async () => await fx.UseCases.Delete(created.Id),
            Throws.InstanceOf<WorkspaceNotFoundError>());
    }

    [Test]
    public async Task Delete_is_refused_while_the_instances_is_running_under_this_plane()
    {
        using var fx = RegistryFixture.Create();
        var created = await fx.CreateAlpha();
        fx.RunningProbe.RunningIds.Add(created.Id);

        var error = Assert.Throws<InstanceRunningDeleteRefusalError>(
            () => fx.UseCases.Delete(created.Id).GetAwaiter().GetResult());

        Assert.That(error, Is.Not.Null);
        Assert.That(error!.Message, Does.Contain("Cannot delete workspace 'alpha'"));
        Assert.That(error!.Message, Does.Contain("Stop it first."));
        // The refusal leaves the entry in place.
        Assert.That(await fx.UseCases.List(), Has.Count.EqualTo(1));
    }

    [Test]
    public async Task Delete_proceeds_once_the_instance_is_no_longer_running()
    {
        using var fx = RegistryFixture.Create();
        var created = await fx.CreateAlpha();
        fx.RunningProbe.RunningIds.Add(created.Id);
        fx.RunningProbe.RunningIds.Remove(created.Id);

        await fx.UseCases.Delete(created.Id);

        Assert.That(await fx.UseCases.List(), Is.Empty);
    }

    [Test]
    public async Task Malformed_id_is_not_found_before_any_lookup()
    {
        using var fx = RegistryFixture.Create();
        await fx.CreateAlpha();

        AssertNotFound(async () => await fx.UseCases.Get("bogus"), "Workspace not found: bogus");
    }

    private const string AlphaDataDir = "C:/data/alpha";

    // -- named asserts ---------------------------------------------------------

    /// <summary>
    /// Asserts the async action fails as a duplicate entry with the
    /// exact message (a wrong exception type surfaces as the test
    /// failure itself). The task is awaited to completion so a
    /// synchronously raised error is still observed.
    /// </summary>
    private static void AssertDuplicateName(AsyncTestDelegate action, string message)
    {
        var error = Assert.Throws<DuplicateEntryError>(
            () => action().GetAwaiter().GetResult());
        Assert.That(error, Is.Not.Null);
        Assert.That(error!.Message, Is.EqualTo(message));
    }

    /// <summary>Asserts the async action fails as a not-found with the exact message.</summary>
    private static void AssertNotFound(AsyncTestDelegate action, string message)
    {
        var error = Assert.Throws<WorkspaceNotFoundError>(
            () => action().GetAwaiter().GetResult());
        Assert.That(error, Is.Not.Null);
        Assert.That(error!.Message, Is.EqualTo(message));
    }
}
