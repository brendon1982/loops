using ControlPlane.Application.Workspaces;

namespace ControlPlane.Application.Tests.Workspaces;

/// <summary>
/// The entry's field rules (WorkspaceFields), message-for-message with
/// the Python store's <c>_validate</c>: name, absolute paths, "" as the
/// normalized form of omitted optional paths, quote rejection on
/// launch_command, the port range, and 32-hex id validation (a
/// malformed id is "not found", never a bad request).
/// </summary>
[TestFixture]
public class WorkspaceFieldsTests
{
    [Test]
    public void Name_must_be_non_empty()
    {
        var error = ValidationFailure(() => Validate(name: "   "));

        Assert.That(error.Message, Is.EqualTo("name must be a non-empty string."));
    }

    [Test]
    public void Name_is_trimmed()
    {
        var result = Validate(name: "  alpha  ");

        Assert.That(result.Name, Is.EqualTo("alpha"));
    }

    [Test]
    public void Workspace_directory_must_be_absolute()
    {
        var error = ValidationFailure(() => Validate(workspaceDirectory: "relative/path"));

        Assert.That(error.Message,
            Is.EqualTo("workspace_directory must be an absolute path, got: relative/path"));
    }

    [Test]
    public void Data_dir_must_be_a_non_empty_string()
    {
        var error = ValidationFailure(() => Validate(dataDir: ""));

        Assert.That(error.Message, Is.EqualTo("data_dir must be a non-empty string."));
    }

    [Test]
    public void Omitted_optional_paths_normalize_to_empty_string()
    {
        var result = Validate();

        Assert.That(result.WorktreeRoot, Is.EqualTo(""));
        Assert.That(result.DistDir, Is.EqualTo(""));
        Assert.That(result.LaunchCommand, Is.EqualTo(""));
    }

    [Test]
    public void Provided_optional_paths_are_normalized_like_required_ones()
    {
        var result = Validate(worktreeRoot: "C:/wd/alpha/./../main", distDir: "C:/dist");

        Assert.That(result.WorktreeRoot,
            Is.EqualTo(OperatingSystem.IsWindows() ? "C:\\wd\\main" : "C:/wd/main"));
        Assert.That(result.DistDir,
            Is.EqualTo(OperatingSystem.IsWindows() ? "C:\\dist" : "C:/dist"));
    }

    [Test]
    public void Launch_command_is_trimmed()
    {
        var result = Validate(launchCommand: "  serve --port 8080  ");

        Assert.That(result.LaunchCommand, Is.EqualTo("serve --port 8080"));
    }

    [TestCase("\"quoted\"")]
    [TestCase("'single'")]
    public void Launch_command_rejects_quote_characters(string command)
    {
        var error = ValidationFailure(() => Validate(launchCommand: command));

        Assert.That(error.Message,
            Is.EqualTo("launch_command must not contain double-quote characters."));
    }

    [TestCase(0L)]
    [TestCase(65536L)]
    public void Port_must_be_within_1_to_65535(long port)
    {
        var error = ValidationFailure(() => Validate(port: port));

        Assert.That(error.Message, Is.EqualTo("port must be between 1 and 65535."));
    }

    [Test]
    public void Port_is_required()
    {
        var error = ValidationFailure(() => Validate(port: null));

        Assert.That(error.Message, Is.EqualTo("port must be an integer."));
    }

    [Test]
    public void Port_range_bounds_are_accepted()
    {
        Assert.That(Validate(port: 1).Port, Is.EqualTo(1));
        Assert.That(Validate(port: 65535).Port, Is.EqualTo(65535));
    }

    [Test]
    public void Id_must_be_32_lowercase_hex_characters()
    {
        var valid = new string('a', 32);

        Assert.That(WorkspaceFields.ValidateId(valid), Is.EqualTo(valid));
    }

    [TestCase("")]
    [TestCase("not-an-id")]
    [TestCase("AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA")] // uppercase hex is not uuid4 hex
    [TestCase("gggggggggggggggggggggggggggggggg")]
    public void Malformed_id_is_not_found_never_bad_request(string id)
    {
        var error = Assert.Catch<WorkspaceNotFoundError>(() => WorkspaceFields.ValidateId(id));

        Assert.That(error, Is.Not.Null);
        Assert.That(error!.Message, Does.StartWith("Workspace not found:"));
    }

    private static ValidatedWorkspace Validate(
        string name = "alpha",
        string workspaceDirectory = "C:/wd/alpha",
        string dataDir = "C:/data/alpha",
        string? worktreeRoot = null,
        string? distDir = null,
        string? launchCommand = null,
        long? port = 8080)
        => WorkspaceFields.Validate(name, workspaceDirectory, dataDir,
            worktreeRoot, distDir, launchCommand, port);

    private static RegistryValidationError ValidationFailure(TestDelegate action)
    {
        var error = Assert.Catch<RegistryValidationError>(action);
        Assert.That(error, Is.Not.Null);
        return error!;
    }
}