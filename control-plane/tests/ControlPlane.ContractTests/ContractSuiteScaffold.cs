namespace ControlPlane.ContractTests;

/// <summary>
/// Scaffold for the contract test suite (parity between the C# and
/// Python control planes, per docs/control-plane-api.md). The real
/// suite is a later goal; this placeholder keeps the project wired
/// and the harness discoverable.
///
/// Rule (mirrors the Python test discipline): contract and
/// integration tests must NEVER touch the real src/ralphman/data/ —
/// always a temp data dir.
/// </summary>
[TestFixture]
public class ContractSuiteScaffold
{
    [Test]
    public void Suite_scaffold_is_wired()
    {
        Assert.That(true, Is.True, "Contract test harness placeholder — real suite lands in a later goal.");
    }
}
