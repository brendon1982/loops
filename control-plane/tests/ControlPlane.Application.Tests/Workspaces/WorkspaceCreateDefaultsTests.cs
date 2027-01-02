using ControlPlane.Application.Peers;
using ControlPlane.Application.Workspaces;
using ControlPlane.Kernel.TestHarnesses.Clocks;
using ControlPlane.Kernel.TestHarnesses.Ports;
using ControlPlane.Kernel.TestHarnesses.Shell;
using ControlPlane.Kernel.TestHarnesses.Supervision;
using ControlPlane.Kernel.TestHarnesses.Testing;
using ControlPlane.Kernel.TestHarnesses.Workspaces;

namespace ControlPlane.Application.Tests.Workspaces;

/// <summary>
/// Create-time default resolution end-to-end through the use cases
/// and the race-retry policy, against the real SQLite adapter on a
/// temp data dir (per-test fixture builder): omitted data_dir/port
/// resolve through the injected app-data root and fake port probe; a
/// default-resolved value that loses a uniqueness race re-resolves
/// and retries (bounded at 3 attempts); an explicit value's collision
/// NEVER retries.
/// </summary>
[TestFixture]
public class WorkspaceCreateDefaultsTests
{
    [Test]
    public async Task Omitted_data_dir_and_port_resolve_through_the_injected_seams()
    {
        using var fx = DefaultsFixture.Create();

        var entry = await fx.UseCases.Create(Patch(dataDir: null, port: null));

        var expectedDataDir = Path.Combine(fx.AppDataRoot, "RalphMan", "workspaces", "alpha");
        Assert.That(entry.DataDir, Is.EqualTo(expectedDataDir));
        Assert.That(entry.Port, Is.EqualTo(8000));
        Assert.That(fx.Probe.Probed, Does.Contain(8000));
    }

    [Test]
    public async Task A_resolved_data_dir_collision_re_resolves_and_retries()
    {
        using var fx = DefaultsFixture.Create();
        // The raced writer commits the resolved base data dir between
        // the resolution scan and the insert: the fake repo collides
        // once, the use case re-resolves against fresh state (the
        // -2 suffix) and the second attempt succeeds.
        fx.Repository.CollideBeforeSuccess = 1;

        var entry = await fx.UseCases.Create(Patch(port: 8080));

        var expectedBase = Path.Combine(fx.AppDataRoot, "RalphMan", "workspaces", "alpha");
        Assert.That(entry.DataDir, Is.EqualTo(expectedBase + "-2"));
        Assert.That(fx.Repository.InsertAttempts, Is.EqualTo(2));
    }

    [Test]
    public async Task An_exhausted_retry_budget_reraises_the_duplicate_error()
    {
        using var fx = DefaultsFixture.Create();
        // Three colliding attempts exhaust the budget: the last
        // collision is re-raised.
        fx.Repository.CollideBeforeSuccess = 3;

        var error = Assert.Throws<DuplicateEntryError>(
            () => fx.UseCases.Create(Patch(port: 8080)).GetAwaiter().GetResult());

        Assert.That(error, Is.Not.Null);
        Assert.That(fx.Repository.InsertAttempts, Is.EqualTo(3));
        // The REAL database must be empty — the phantoms live only in
        // the shadow list, so List() (which includes them for the
        // re-resolution) is not the right assertion here.
        Assert.That(await fx.Repository.Inner.List(), Is.Empty);
    }

    [Test]
    public async Task An_explicit_value_collision_never_retries()
    {
        using var fx = DefaultsFixture.Create();
        // The caller supplied the colliding data dir explicitly: the
        // collision is a plain rejection, not a race — one attempt only.
        await fx.UseCases.Create(Patch(dataDir: "C:/data/taken", port: 8080, name: "first"));
        fx.Repository.CollideBeforeSuccess = 5; // would retry if it were allowed to

        var error = Assert.Throws<DuplicateEntryError>(
            () => fx.UseCases.Create(Patch(dataDir: "C:/data/taken", port: 8081, name: "second"))
                .GetAwaiter().GetResult());

        Assert.That(error, Is.Not.Null);
        Assert.That(fx.Repository.InsertAttempts, Is.EqualTo(2),
            "the first create plus exactly one attempt for the colliding one");
    }

    [Test]
    public async Task An_explicit_port_collision_is_the_repos_normal_duplicate_path()
    {
        using var fx = DefaultsFixture.Create();
        // Ports are not uniqueness-checked in the registry; the
        // explicit path simply stores the value. The omitted path is
        // the one the scan and probe serve.
        var entry = await fx.UseCases.Create(Patch(port: 8123));

        Assert.That(entry.Port, Is.EqualTo(8123));
        Assert.That(fx.Probe.Probed, Is.Empty, "an explicit port never reaches the probe");
    }

    [Test]
    public async Task An_omitted_data_dir_disambiguates_against_existing_entries()
    {
        using var fx = DefaultsFixture.Create();
        await fx.UseCases.Create(Patch(dataDir: null, port: 8080, name: "alpha"));

        var second = await fx.UseCases.Create(Patch(dataDir: null, port: 8081, name: "beta"));
        var baseDir = Path.Combine(fx.AppDataRoot, "RalphMan", "workspaces", "alpha");
        Assert.That(second.DataDir, Is.EqualTo(baseDir + "-2"));
    }

    private const string AlphaDirectory = "C:/wd/alpha";

    /// <summary>
    /// A fake repository that collides the first <see cref="CollideBeforeSuccess"/>
    /// inserts of a DEFAULT-resolved data dir, then succeeds — the
    /// raced-writer scenario the retry policy exists for. Every other
    /// operation delegates to the real SQLite adapter.
    /// </summary>
    private sealed class CollidingRepository : IWorkspaceRepository
    {
        private readonly SqliteAdapter _inner;

        public CollidingRepository(string dataDir) => _inner = new SqliteAdapter(dataDir);

        /// <summary>The real database behind the phantom shadow list.</summary>
        public IWorkspaceRepository Inner => _inner;

        public int CollideBeforeSuccess { get; set; }

        public int InsertAttempts { get; private set; }

        /// <summary>
        /// The phantom rows the simulated racing writer committed: the
        /// colliding attempt records the conflicting entry in this
        /// shadow list (NOT the database), so the re-resolution sees
        /// it in fresh registry state exactly like a real committed
        /// writer would.
        /// </summary>
        private readonly List<WorkspaceEntry> _phantoms = [];

        public async Task<WorkspaceEntry> Insert(string workspaceId, ValidatedWorkspace fields,
            double now, CancellationToken cancellationToken = default)
        {
            InsertAttempts++;
            if (InsertAttempts <= CollideBeforeSuccess)
            {
                _phantoms.Add(WorkspaceEntryBuilder.Create()
                    .WithId("raced-" + InsertAttempts)
                    .WithName(fields.Name)
                    .WithWorkspaceDirectory(fields.WorkspaceDirectory)
                    .WithDataDir(fields.DataDir)
                    .WithWorktreeRoot(fields.WorktreeRoot)
                    .WithDistDir(fields.DistDir)
                    .WithLaunchCommand(fields.LaunchCommand)
                    .WithPort(fields.Port)
                    .WithCreated(now)
                    .WithUpdated(now)
                    .Build());
                throw new DuplicateEntryError(
                    "Another workspace already uses the data dir: " + fields.DataDir);
            }

            return await _inner.Insert(workspaceId, fields, now, cancellationToken);
        }

        public async Task<IReadOnlyList<WorkspaceEntry>> List(CancellationToken cancellationToken = default) =>
            (await _inner.List(cancellationToken)).Concat(_phantoms).ToList();

        public Task<WorkspaceEntry> Get(string workspaceId, CancellationToken cancellationToken = default) =>
            _inner.Get(workspaceId, cancellationToken);

        public Task<WorkspaceEntry> Update(string workspaceId, string excludeId,
            ValidatedWorkspace fields, double now, CancellationToken cancellationToken = default) =>
            _inner.Update(workspaceId, excludeId, fields, now, cancellationToken);

        public Task Delete(string workspaceId, CancellationToken cancellationToken = default) =>
            _inner.Delete(workspaceId, cancellationToken);
    }

    /// <summary>The real adapter behind the colliding fake.</summary>
    private sealed class SqliteAdapter : IWorkspaceRepository
    {
        private readonly Infrastructure.Workspaces.SqliteWorkspaceRepository _inner;

        public SqliteAdapter(string dataDir) =>
            _inner = new Infrastructure.Workspaces.SqliteWorkspaceRepository(dataDir);

        public Task<IReadOnlyList<WorkspaceEntry>> List(CancellationToken cancellationToken = default) =>
            _inner.List(cancellationToken);

        public Task<WorkspaceEntry> Get(string workspaceId, CancellationToken cancellationToken = default) =>
            _inner.Get(workspaceId, cancellationToken);

        public Task<WorkspaceEntry> Insert(string workspaceId, ValidatedWorkspace fields,
            double now, CancellationToken cancellationToken = default) =>
            _inner.Insert(workspaceId, fields, now, cancellationToken);

        public Task<WorkspaceEntry> Update(string workspaceId, string excludeId,
            ValidatedWorkspace fields, double now, CancellationToken cancellationToken = default) =>
            _inner.Update(workspaceId, excludeId, fields, now, cancellationToken);

        public Task Delete(string workspaceId, CancellationToken cancellationToken = default) =>
            _inner.Delete(workspaceId, cancellationToken);
    }

    /// <summary>Fixed-root resolver: the real profile is never read.</summary>
    private sealed class FixedAppDataRoot : IAppDataRootResolver
    {
        private readonly string _root;

        public FixedAppDataRoot(string root) => _root = root;

        public string Resolve() => _root;
    }

    // -- fixture builders ------------------------------------------------------

    private sealed class DefaultsFixture : IDisposable
    {
        public TempDataDirFixture DataDir { get; } = TempDataDirFixture.Create();

        public FakePortProbe Probe { get; } = new();

        public CollidingRepository Repository { get; private set; } = null!;

        public string AppDataRoot { get; private set; } = string.Empty;

        public WorkspaceUseCases UseCases { get; private set; } = null!;

        public static DefaultsFixture Create()
        {
            var fixture = new DefaultsFixture();
            fixture.Repository = new CollidingRepository(fixture.DataDir.DataDir);
            fixture.AppDataRoot = Path.Combine(fixture.DataDir.DataDir, "appdata");
            var defaults = new WorkspaceDefaults(
                new FixedAppDataRoot(fixture.AppDataRoot), fixture.Probe);
            fixture.UseCases = new WorkspaceUseCases(
                fixture.Repository, new RegistryFixture.SequenceIdGenerator(),
                new FakeClock(), defaults: defaults);
            return fixture;
        }

        public void Dispose() => DataDir.Dispose();
    }

    private static WorkspacePatch Patch(
        string? dataDir = null, long? port = 8080, string name = "alpha")
    {
        // The defaults scenarios key on OMITTED data_dir/port (the
        // create-time resolution paths); a null argument means the
        // field stays absent, not explicit-null.
        var builder = WorkspacePatchBuilder.Create()
            .WithName(name)
            .WithWorkspaceDirectory(AlphaDirectory);
        if (dataDir is not null)
        {
            builder = builder.WithDataDir(dataDir);
        }

        if (port is not null)
        {
            builder = builder.WithPort(port.Value);
        }

        return builder.Build();
    }
}
