using ControlPlane.Application.Workspaces;

namespace ControlPlane.Kernel.TestHarnesses.Workspaces;

/// <summary>
/// Fluent builder for <see cref="WorkspacePatch"/>. Every field is a
/// tri-state (absent / explicit-null / value), and the builder never
/// collapses those states silently:
/// <list type="bullet">
/// <item>Fields start absent ("leave unchanged" on update;
/// "resolve the create-time default" for data_dir).</item>
/// <item><c>WithX(value)</c> sets the field to a value.</item>
/// <item><c>WithX()</c> (no argument) marks it explicit-null — the
/// state the field rules reject on the wire.</item>
/// <item><c>OmitX()</c> returns a previously-set field to the
/// absent state.</item>
/// </list>
/// <see cref="Create"/> builds the all-absent patch (the empty
/// request body), matching <see cref="WorkspacePatch.Empty"/>.
/// </summary>
public sealed class WorkspacePatchBuilder
{
    private StringField _name = StringField.Omitted;
    private StringField _workspaceDirectory = StringField.Omitted;
    private StringField _dataDir = StringField.Omitted;
    private StringField _worktreeRoot = StringField.Omitted;
    private StringField _distDir = StringField.Omitted;
    private StringField _launchCommand = StringField.Omitted;
    private LongField _port = LongField.Omitted;

    public static WorkspacePatchBuilder Create() => new();

    public WorkspacePatchBuilder WithName(string value) => Set(ref _name, value);

    public WorkspacePatchBuilder WithWorkspaceDirectory(string value)
        => Set(ref _workspaceDirectory, value);

    public WorkspacePatchBuilder WithDataDir(string value) => Set(ref _dataDir, value);

    public WorkspacePatchBuilder WithWorktreeRoot(string value) => Set(ref _worktreeRoot, value);

    public WorkspacePatchBuilder WithDistDir(string value) => Set(ref _distDir, value);

    public WorkspacePatchBuilder WithLaunchCommand(string value) => Set(ref _launchCommand, value);

    public WorkspacePatchBuilder WithPort(long value)
    {
        _port = LongField.Of(value);
        return this;
    }

    /// <summary>Marks a string field explicit-null (the wire-rejected state).</summary>
    public WorkspacePatchBuilder WithName() => SetNull(ref _name);

    public WorkspacePatchBuilder WithWorkspaceDirectory() => SetNull(ref _workspaceDirectory);

    public WorkspacePatchBuilder WithDataDir() => SetNull(ref _dataDir);

    public WorkspacePatchBuilder WithWorktreeRoot() => SetNull(ref _worktreeRoot);

    public WorkspacePatchBuilder WithDistDir() => SetNull(ref _distDir);

    public WorkspacePatchBuilder WithLaunchCommand() => SetNull(ref _launchCommand);

    /// <summary>Marks the port field explicit-null (the wire-rejected state).</summary>
    public WorkspacePatchBuilder WithPort()
    {
        _port = LongField.Null;
        return this;
    }

    /// <summary>Returns a field to the absent state after it was set.</summary>
    public WorkspacePatchBuilder OmitName() => Omit(ref _name);

    public WorkspacePatchBuilder OmitWorkspaceDirectory() => Omit(ref _workspaceDirectory);

    public WorkspacePatchBuilder OmitDataDir() => Omit(ref _dataDir);

    public WorkspacePatchBuilder OmitWorktreeRoot() => Omit(ref _worktreeRoot);

    public WorkspacePatchBuilder OmitDistDir() => Omit(ref _distDir);

    public WorkspacePatchBuilder OmitLaunchCommand() => Omit(ref _launchCommand);

    public WorkspacePatchBuilder OmitPort()
    {
        _port = LongField.Omitted;
        return this;
    }

    public WorkspacePatch Build() => new(
        _name, _workspaceDirectory, _dataDir, _worktreeRoot,
        _distDir, _launchCommand, _port);

    private WorkspacePatchBuilder Set(ref StringField field, string value)
    {
        field = StringField.Of(value);
        return this;
    }

    private WorkspacePatchBuilder SetNull(ref StringField field)
    {
        field = StringField.Null;
        return this;
    }

    private WorkspacePatchBuilder Omit(ref StringField field)
    {
        field = StringField.Omitted;
        return this;
    }
}