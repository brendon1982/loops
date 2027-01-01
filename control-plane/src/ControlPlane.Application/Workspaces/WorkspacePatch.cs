namespace ControlPlane.Application.Workspaces;

/// <summary>
/// A request-body field's wire state: the three states the Python
/// handler's <c>field in body</c> checks distinguish.
/// </summary>
public enum WireState
{
    /// <summary>The field is absent from the body.</summary>
    Absent,

    /// <summary>The field is present with an explicit null.</summary>
    Null,

    /// <summary>The field carries a value.</summary>
    Value,
}

/// <summary>
/// One request-body string field, distinguishing the three states the
/// Python handler's <c>field in body</c> checks see: absent
/// (<see cref="Omitted"/> — "leave unchanged" on update; "resolve the
/// create-time default" for data_dir), explicit <c>null</c>
/// (<see cref="Null"/>, a type error the field rules reject), and a
/// string value (<see cref="Value"/>). The host builds this from the
/// JSON document; the application layer never sees raw JSON.
/// </summary>
public readonly record struct StringField(WireState State, string? Value)
{
    public static readonly StringField Omitted = new(WireState.Absent, null);
    public static readonly StringField Null = new(WireState.Null, null);

    public static StringField Of(string? value) => new(WireState.Value, value);

    /// <summary>The merge semantics: absent/null mean "leave unchanged".</summary>
    public string? MergeValue => State == WireState.Value ? Value : null;

    /// <summary>True when the field carries a string value.</summary>
    public bool IsValue => State == WireState.Value;

    /// <summary>The string value when present, else the field name's type error.</summary>
    public string RequireValue(string field) =>
        IsValue ? Value! : throw new RegistryValidationError($"{field} must be a string.");
}

/// <summary>One request-body integer field, same three states.</summary>
public readonly record struct LongField(WireState State, long? Value)
{
    public static readonly LongField Omitted = new(WireState.Absent, null);
    public static readonly LongField Null = new(WireState.Null, null);

    public static LongField Of(long? value) => new(WireState.Value, value);

    /// <summary>The merge semantics: absent/null mean "leave unchanged".</summary>
    public long? MergeValue => State == WireState.Value ? Value : null;

    /// <summary>True when the field carries an integer value.</summary>
    public bool IsValue => State == WireState.Value;

    /// <summary>The integer value when present, else the type error.</summary>
    public long RequireValue(string field) =>
        IsValue ? Value!.Value : throw new RegistryValidationError($"{field} must be an integer.");
}

/// <summary>
/// The update request's fields after wire parsing: every field carries
/// its three-state marker so the use cases can tell "absent" from
/// "explicit null" from "value" — the distinction the Python handler's
/// <c>field in body</c> checks make (create-time default resolution
/// keys on absence; validation keys on null-vs-string). <c>""</c> on
/// worktree_root/dist_dir/launch_command is an explicit reset value,
/// not "unchanged".
/// </summary>
public sealed record WorkspacePatch(
    StringField Name,
    StringField WorkspaceDirectory,
    StringField DataDir,
    StringField WorktreeRoot,
    StringField DistDir,
    StringField LaunchCommand,
    LongField Port)
{
    /// <summary>An all-absent patch (an empty request body).</summary>
    public static WorkspacePatch Empty { get; } = new(
        StringField.Omitted, StringField.Omitted, StringField.Omitted,
        StringField.Omitted, StringField.Omitted, StringField.Omitted,
        LongField.Omitted);
}