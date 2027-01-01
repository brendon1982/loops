using ControlPlane.Kernel.TestHarnesses;
using System.Text.Json;
using ControlPlane.Application.Supervision;
using ControlPlane.Application.Workspaces;
using ControlPlane.Host.Execution;
using Microsoft.AspNetCore.Http;
using Microsoft.AspNetCore.Http.HttpResults;

namespace ControlPlane.Host.Tests;

/// <summary>
/// The use-case executor seam: success passthrough (sync and async),
/// each mapped exception → its status code with the message served
/// verbatim as {"error": ...}, the unmapped → 500 + warning-log
/// path, and the exact-type table lookup (a subclass never inherits
/// its base's mapping). No HTTP host is booted — the mapped result is
/// read directly off its <see cref="JsonHttpResult{TValue}"/> shape so
/// the served status and body are asserted without a request pipeline.
/// </summary>
[TestFixture]
public class UseCaseExecutorTests
{
    // Per-test instance: NUnit builds one fixture per test, but the
    // recorder must never leak across a shared instance (the suite's
    // isolation discipline).
    private SupervisionFakes.FakeLog Log { get; set; } = null!;
    private UseCaseExecutor Executor { get; set; } = null!;

    [SetUp]
    public void BuildExecutor()
    {
        Log = new SupervisionFakes.FakeLog();
        Executor = new UseCaseExecutor(Log);
    }

    // -- fixture builders ----------------------------------------------------

    /// <summary>Runs the given use case through the executor and reads its served shape.</summary>
    private (int Status, string Body) Serve(Func<IResult> useCase) =>
        ServeShape(Executor.Execute(useCase));

    /// <summary>Async-path counterpart of <see cref="Serve"/>.</summary>
    private async Task<(int Status, string Body)> ServeAsync(Func<Task<IResult>> useCase) =>
        ServeShape(await Executor.ExecuteAsync(useCase));

    /// <summary>
    /// Reads a result's served status and body WITHOUT executing it
    /// through a bare context (the typed executer requires a full
    /// request-site the unit fixture does not boot): the mapped result
    /// is always <see cref="JsonHttpResult{TValue}"/> — its typed
    /// properties carry the payload and the status code directly.
    /// </summary>
    private static (int Status, string Body) ServeShape(IResult result)
    {
        // The mapped result is always a JsonHttpResult<T> whose T
        // varies (the executor's anonymous error payload); the
        // members are read reflectively rather than by cast.
        var jsonType = result.GetType();
        Assert.That(jsonType.IsGenericType
            && jsonType.GetGenericTypeDefinition() == typeof(JsonHttpResult<>));
        var value = jsonType.GetProperty("Value")!.GetValue(result);
        var statusCode = (int?)jsonType.GetProperty("StatusCode")!.GetValue(result);
        Assert.That(statusCode, Is.Not.Null);
        // The wire format is replicated here (the result's own
        // serializer settings are read reflectively); the encoder is
        // the default one Results.Json serves with, which escapes
        // '<', '>', '&' and apostrophes as \uXXXX.
        var options = jsonType.GetProperty("JsonSerializerOptions")?.GetValue(result)
            as JsonSerializerOptions
            ?? new JsonSerializerOptions
            {
                Encoder = System.Text.Encodings.Web.JavaScriptEncoder.Default,
            };
        return (statusCode!.Value,
            value is string text ? text : JsonSerializer.Serialize(value, options));
    }

    private static IResult Ok() => Results.Json(new { ok = true });

    // -- success passthrough --------------------------------------------------

    [Test]
    public void Success_result_is_passed_through_untouched()
    {
        var expected = Ok();

        var result = Executor.Execute(() => expected);

        Assert.That(result, Is.SameAs(expected));
        Assert.That(Log.Records, Is.Empty);
    }

    [Test]
    public async Task Async_success_result_is_passed_through_untouched()
    {
        var expected = Ok();

        var result = await Executor.ExecuteAsync(async () => await Task.FromResult(expected));

        Assert.That(result, Is.SameAs(expected));
        Assert.That(Log.Records, Is.Empty);
    }

    // -- the mapped table ------------------------------------------------------

    [Test]
    public void Workspace_not_found_maps_to_404_with_the_message_verbatim()
    {
        var (status, body) = Serve(() =>
            throw new WorkspaceNotFoundError("Workspace not found: abc"));

        Assert.Multiple(() =>
        {
            Assert.That(status, Is.EqualTo(404));
            Assert.That(body, Is.EqualTo("{\"error\":\"Workspace not found: abc\"}"));
            // A mapped exception is served, not swallowed: no warning
            // log (that is the unmapped path's job).
            Assert.That(Log.Records, Is.Empty);
        });
    }

    [Test]
    public async Task Duplicate_entry_maps_to_409_not_its_base_400()
    {
        // DuplicateEntryError derives from RegistryValidationError:
        // the exact-type lookup must not let the base's 400 win.
        var (status, body) = Serve(() =>
            throw new DuplicateEntryError("A workspace named 'alpha' already exists."));

        Assert.Multiple(() =>
        {
            Assert.That(status, Is.EqualTo(409));
            Assert.That(body,
                Is.EqualTo("{\"error\":\"A workspace named \\u0027alpha\\u0027 already exists.\"}"));
        });
    }

    [Test]
    public async Task Validation_error_maps_to_400()
    {
        var (status, body) = Serve(() =>
            throw new RegistryValidationError("port must be between 1 and 65535."));

        Assert.Multiple(() =>
        {
            Assert.That(status, Is.EqualTo(400));
            Assert.That(body, Is.EqualTo("{\"error\":\"port must be between 1 and 65535.\"}"));
        });
    }

    [Test]
    public void Already_running_maps_to_409()
    {
        var (status, _) = Serve(() =>
            throw new InstanceAlreadyRunningError("Instance 'alpha' is already running (pid 42)."));

        Assert.That(status, Is.EqualTo(409));
    }

    [Test]
    public void Running_delete_refusal_maps_to_409()
    {
        var (status, _) = Serve(() =>
            throw new InstanceRunningDeleteRefusalError("Cannot delete workspace 'alpha'."));

        Assert.That(status, Is.EqualTo(409));
    }

    [Test]
    [TestCase(typeof(System.ComponentModel.Win32Exception))]
    [TestCase(typeof(System.IO.FileNotFoundException))]
    [TestCase(typeof(InvalidOperationException))]
    public void Spawn_failure_exceptions_map_to_409(Type exceptionType)
    {
        var exception = (Exception)Activator.CreateInstance(exceptionType, "bad interpreter")!;

        var (status, _) = Serve(() => throw exception);

        Assert.That(status, Is.EqualTo(409));
    }

    [Test]
    public async Task The_async_path_maps_exceptions_too()
    {
        var (status, body) = await ServeAsync(() => Task.FromException<IResult>(
            new WorkspaceNotFoundError("Workspace not found: xyz")));

        Assert.Multiple(() =>
        {
            Assert.That(status, Is.EqualTo(404));
            Assert.That(body, Is.EqualTo("{\"error\":\"Workspace not found: xyz\"}"));
        });
    }

    // -- the unmapped path ------------------------------------------------------

    [Test]
    public void Unmapped_exception_is_500_generic_and_logged_as_warning()
    {
        var boom = new TimeoutException("the database exploded");

        var (status, body) = Serve(() => throw boom);

        Assert.Multiple(() =>
        {
            Assert.That(status, Is.EqualTo(500));
            Assert.That(body, Is.EqualTo("{\"error\":\"An unexpected error occurred.\"}"));
            Assert.That(Log.Records, Has.Count.EqualTo(1));
            Assert.That(Log.Records[0].Level, Is.EqualTo("warning"));
        });
    }
}
