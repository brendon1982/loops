namespace ControlPlane.Kernel.TestHarnesses.Fixtures;

/// <summary>
/// The only sanctioned cross-cutting test concern: a temp directory
/// under the system temp root (never the repo's real data dir), owned
/// by one fixture instance and lost on disposal, best-effort. The
/// registry-wide temp-root sweep only works with a per-fixture path —
/// that is why this is not per-test builder state.
/// </summary>
public sealed class TempDataDirFixture : IDisposable
{
    private TempDataDirFixture(string dataDir) => DataDir = dataDir;

    public string DataDir { get; }

    public static TempDataDirFixture Create()
    {
        var dataDir = Path.Combine(Path.GetTempPath(),
            "cp-unit-" + Path.GetFileName(Path.GetRandomFileName()));
        Directory.CreateDirectory(dataDir);
        return new TempDataDirFixture(dataDir);
    }

    public void Dispose()
    {
        try
        {
            Directory.Delete(DataDir, recursive: true);
        }
        catch (IOException)
        {
            // Temp-dir cleanup is best-effort.
        }
    }
}
