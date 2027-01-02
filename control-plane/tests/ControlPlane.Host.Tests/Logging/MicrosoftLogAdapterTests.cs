using ControlPlane.Host.Logging;
using Microsoft.Extensions.Logging;

namespace ControlPlane.Host.Tests.Logging;

/// <summary>
/// The application log port over <see cref="ILogger"/>: the structured
/// payload — template, arguments, exception — must reach the logger
/// intact. The recorder below is a minimal in-memory <see cref="ILogger"/>
/// (no NuGet beyond the approved set); asserting on the captured
/// state proves the adapter forwards the template and args as-is, so
/// downstream log aggregators can still query on the individual fields.
/// </summary>
[TestFixture]
public class MicrosoftLogAdapterTests
{
    [Test]
    public void Debug_forwards_template_and_args_as_the_structured_state()
    {
        Adapter.Debug("Instance '{WorkspaceId}' died at pid={Pid}", "abc123", 4242);

        Assert.Multiple(() =>
        {
            Assert.That(Logger.Records, Has.Count.EqualTo(1));
            var record = Logger.Records[0];
            Assert.That(record.Level, Is.EqualTo(LogLevel.Debug));
            Assert.That(record.MessageTemplate,
                Is.EqualTo("Instance '{WorkspaceId}' died at pid={Pid}"));
            Assert.That(record.Args, Is.EqualTo(new object?[] { "abc123", 4242 }));
            Assert.That(record.Error, Is.Null);
        });
    }

    [Test]
    public void Information_forwards_template_and_args_as_the_structured_state()
    {
        Adapter.Information(
            "Workspace interpreter resolved to '{Interpreter}' via {Source}",
            @"C:\venv\Scripts\python.exe", "Discovered");

        Assert.Multiple(() =>
        {
            Assert.That(Logger.Records, Has.Count.EqualTo(1));
            var record = Logger.Records[0];
            Assert.That(record.Level, Is.EqualTo(LogLevel.Information));
            Assert.That(record.MessageTemplate,
                Is.EqualTo(
                    "Workspace interpreter resolved to '{Interpreter}' via {Source}"));
            Assert.That(record.Args, Is.EqualTo(new object?[]
            {
                @"C:\venv\Scripts\python.exe", "Discovered",
            }));
        });
    }

    [Test]
    public void Warning_forwards_template_and_args_as_the_structured_state()
    {
        Adapter.Warning("Port probe failed for port {Port}; skipping", 8080);

        Assert.Multiple(() =>
        {
            Assert.That(Logger.Records, Has.Count.EqualTo(1));
            var record = Logger.Records[0];
            Assert.That(record.Level, Is.EqualTo(LogLevel.Warning));
            Assert.That(record.MessageTemplate,
                Is.EqualTo("Port probe failed for port {Port}; skipping"));
            Assert.That(record.Args, Is.EqualTo(new object?[] { 8080 }));
        });
    }

    [Test]
    public void The_exception_overloads_travel_with_the_exception_as_state()
    {
        var boom = new TimeoutException("the wait exploded");

        Adapter.Debug(boom, "Wait for pid={Pid} failed; probing exit code", 4242);
        Adapter.Warning(boom, "Stopping instance '{WorkspaceName}' failed", "alpha");

        Assert.Multiple(() =>
        {
            Assert.That(Logger.Records, Has.Count.EqualTo(2));
            Assert.That(Logger.Records[0].Level, Is.EqualTo(LogLevel.Debug));
            Assert.That(Logger.Records[0].Error, Is.SameAs(boom));
            Assert.That(Logger.Records[0].MessageTemplate,
                Is.EqualTo("Wait for pid={Pid} failed; probing exit code"));
            Assert.That(Logger.Records[0].Args, Is.EqualTo(new object?[] { 4242 }));
            Assert.That(Logger.Records[1].Level, Is.EqualTo(LogLevel.Warning));
            Assert.That(Logger.Records[1].Error, Is.SameAs(boom));
            Assert.That(Logger.Records[1].Args, Is.EqualTo(new object?[] { "alpha" }));
        });
    }

    [Test]
    public void An_arg_free_call_forwards_the_template_untouched()
    {
        Adapter.Warning("An unexpected error occurred.");

        Assert.Multiple(() =>
        {
            Assert.That(Logger.Records, Has.Count.EqualTo(1));
            Assert.That(Logger.Records[0].MessageTemplate,
                Is.EqualTo("An unexpected error occurred."));
            Assert.That(Logger.Records[0].Args, Is.Empty);
        });
    }

    /// <summary>One captured structured log record.</summary>
    private sealed record LogRecord(
        LogLevel Level,
        EventId EventId,
        Exception? Error,
        string MessageTemplate,
        object?[] Args);

    /// <summary>
    /// Records what the adapter hands the logger, verbatim: the
    /// template string and the argument array are captured as-is
    /// (never pre-rendered), the exception as the state.
    /// </summary>
    private sealed class RecordingLogger : ILogger
    {
        public List<LogRecord> Records { get; } = [];

        public IDisposable? BeginScope<TState>(TState state) where TState : notnull => null;

        public bool IsEnabled(LogLevel logLevel) => true;

        public void Log<TState>(LogLevel logLevel, EventId eventId, TState state,
            Exception? exception, Func<TState, Exception?, string> formatter)
        {
            // The extension-method overloads pass the template as the
            // state (a raw string when there are no formatted
            // properties) plus an ImmutableDictionary of named
            // properties carrying the values and the
            // "{OriginalFormat}" template.
            var template = state as string ?? "";
            var args = new List<object?>();
            if (state is IEnumerable<KeyValuePair<string, object?>> pairs)
            {
                foreach (var pair in pairs)
                {
                    if (pair.Key == "{OriginalFormat}")
                    {
                        template = (string?)pair.Value ?? template;
                    }
                    else
                    {
                        args.Add(pair.Value);
                    }
                }
            }

            Records.Add(new LogRecord(logLevel, eventId, exception, template, args.ToArray()));
        }
    }

    private RecordingLogger Logger { get; set; } = null!;
    private MicrosoftLogAdapter Adapter { get; set; } = null!;

    [SetUp]
    public void BuildAdapter()
    {
        Logger = new RecordingLogger();
        Adapter = new MicrosoftLogAdapter(Logger);
    }
}
