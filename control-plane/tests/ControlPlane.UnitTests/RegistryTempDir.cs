namespace ControlPlane.UnitTests;

/// <summary>
/// NUnit fixture base providing a temp directory fixture: every test
/// gets a fresh dir under the system temp root (never the repo's real
/// data dir) and loses it after the test, best-effort.
/// </summary>
public abstract class RegistryTempDirFixture
{
    private string? _dataDir;

    protected string DataDir => _dataDir
        ?? throw new InvalidOperationException("Temp dir fixture not set up.");

    [SetUp]
    public void CreateTempDir()
    {
        _dataDir = Path.Combine(Path.GetTempPath(),
            "cp-unit-" + Path.GetFileName(Path.GetRandomFileName()));
        Directory.CreateDirectory(_dataDir);
    }

    [TearDown]
    public void RemoveTempDir()
    {
        if (_dataDir is null)
        {
            return;
        }

        try
        {
            Directory.Delete(_dataDir, recursive: true);
        }
        catch (IOException)
        {
            // Temp-dir cleanup is best-effort.
        }
    }
}