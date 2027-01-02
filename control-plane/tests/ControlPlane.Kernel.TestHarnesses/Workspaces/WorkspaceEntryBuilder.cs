using ControlPlane.Application.Workspaces;

namespace ControlPlane.Kernel.TestHarnesses.Workspaces;

/// <summary>
/// Fluent builder for <see cref="WorkspaceEntry"/>. Defaults are
/// domain-valid (the "alpha" entry shape the supervision and drift
/// tests assert on); <see cref="With"/> methods override fields one
/// at a time. <see cref="CreateRandom"/> produces a random
/// domain-valid entry: random directory names, a random free port,
/// and a random uuid4-shaped id.
/// </summary>
public sealed class WorkspaceEntryBuilder
{
    private const long PortMin = WorkspaceFields.MinPort;
    private const long PortMax = WorkspaceFields.MaxPort;

    private string _id = new('a', 32);
    private string _name = "alpha";
    private string _workspaceDirectory = "C:/workspaces/alpha";
    private string _dataDir = "C:/workspaces/alpha-data";
    private string _worktreeRoot = "";
    private string _distDir = "";
    private string _launchCommand = "";
    private long _port = 8123;
    private double _created;
    private double _updated;

    /// <summary>An entry with the domain-valid default field values.</summary>
    public static WorkspaceEntryBuilder Create() => new();

    /// <summary>A random, domain-valid entry (random names, free
    /// port, random uuid4-shaped id).</summary>
    public static WorkspaceEntryBuilder CreateRandom()
    {
        var name = "ws-" + Guid.NewGuid().ToString("N")[..8];
        var suffix = Guid.NewGuid().ToString("N")[..8];
        var port = Random.Shared.Next((int)PortMin, (int)PortMax + 1);
        return new WorkspaceEntryBuilder
        {
            _id = Guid.NewGuid().ToString("N"),
            _name = name,
            _workspaceDirectory = "C:/workspaces/" + name + "-" + suffix,
            _dataDir = "C:/workspaces/" + name + "-data-" + suffix,
            _port = port,
            _distDir = "C:/workspaces/" + name + "-dist-" + suffix,
        };
    }

    public WorkspaceEntryBuilder WithId(string value)
    {
        _id = value;
        return this;
    }

    public WorkspaceEntryBuilder WithName(string value)
    {
        _name = value;
        return this;
    }

    public WorkspaceEntryBuilder WithWorkspaceDirectory(string value)
    {
        _workspaceDirectory = value;
        return this;
    }

    public WorkspaceEntryBuilder WithDataDir(string value)
    {
        _dataDir = value;
        return this;
    }

    public WorkspaceEntryBuilder WithWorktreeRoot(string value)
    {
        _worktreeRoot = value;
        return this;
    }

    public WorkspaceEntryBuilder WithDistDir(string value)
    {
        _distDir = value;
        return this;
    }

    public WorkspaceEntryBuilder WithLaunchCommand(string value)
    {
        _launchCommand = value;
        return this;
    }

    public WorkspaceEntryBuilder WithPort(long value)
    {
        _port = value;
        return this;
    }

    public WorkspaceEntryBuilder WithCreated(double value)
    {
        _created = value;
        return this;
    }

    public WorkspaceEntryBuilder WithUpdated(double value)
    {
        _updated = value;
        return this;
    }

    public WorkspaceEntry Build() => new(
        _id, _name, _workspaceDirectory, _dataDir, _worktreeRoot,
        _distDir, _launchCommand, _port, _created, _updated);
}