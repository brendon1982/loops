using ControlPlane.Application.Supervision;
using ControlPlane.Application.Workspaces;

namespace ControlPlane.Host.Execution;

/// <summary>
/// The single seam through which endpoints invoke use cases: runs the
/// use case, returns its result untouched on success, and on failure
/// maps the exception through the ONE global error table to an error
/// <c>IResult</c> (<c>{"error": message}</c> with the mapped status).
/// Endpoints stay translate-only — no per-route try/catch ladders.
///
/// Success shaping stays with the caller (the lambda returns its own
/// <c>IResult</c>); the executor's job is exactly: invoke, map
/// failures, nothing else. Unmapped exceptions are a 500 with a
/// generic message and a warning-level log carrying the exception
/// (never swallowed). Per-route success quirks and route-shaped error
/// messages (e.g. the start route's spawn-failure 409) stay in the
/// route, not here.
/// </summary>
public sealed class UseCaseExecutor
{
    /// <summary>The generic message every unmapped exception is served as.</summary>
    public const string GenericErrorMessage = "An unexpected error occurred.";

    private readonly ILog _log;

    public UseCaseExecutor(ILog log) => _log = log;

    /// <summary>
    /// Runs the use case and returns its result; on exception, maps it
    /// through <see cref="Map"/> to an error result. Named apart from
    /// <see cref="ExecuteAsync"/> (not overloads): a lambda returning
    /// <c>null</c> as a success sentinel is ambiguous across overloads
    /// and only inferable against one shape.
    /// </summary>
    public IResult Execute(Func<IResult> useCase)
    {
        try
        {
            return useCase();
        }
        catch (Exception exc)
        {
            return Map(exc);
        }
    }

    /// <summary>
    /// Async counterpart of <see cref="Execute"/> for routes that
    /// await body reading inside the lambda.
    /// </summary>
    public async Task<IResult> ExecuteAsync(Func<Task<IResult>> useCase)
    {
        try
        {
            return await useCase();
        }
        catch (Exception exc)
        {
            return Map(exc);
        }
    }

    /// <summary>
    /// Runs a use case whose success carries no result of its own
    /// (e.g. a pre-check that only has to prove the id exists before
    /// the route does further work), returning the mapped error
    /// result on failure. Distinct from the <see cref="ExecuteAsync"/>
    /// overloads so a success sentinel can never be confused with a
    /// mapped failure.
    /// </summary>
    public async Task<IResult?> ExecuteCheckAsync(Func<Task> useCase)
    {
        try
        {
            await useCase();
            return null;
        }
        catch (Exception exc)
        {
            return Map(exc);
        }
    }

    /// <summary>
    /// The global exception → status-code table. Every named
    /// application-layer exception maps here; the lookup is exact-type,
    /// so a subclass with a different status (e.g.
    /// <see cref="DuplicateEntryError"/> under its
    /// <see cref="RegistryValidationError"/> base) never inherits the
    /// base's mapping by accident. Unmapped exceptions are 500.
    /// </summary>
    internal IResult Map(Exception exception)
    {
        // Exact-type lookup, subclass fallback, then the unmapped 500.
        foreach (var type in TypePath(exception.GetType()))
        {
            if (Table.TryGetValue(type, out var status))
            {
                return ErrorResult(exception.Message, status);
            }
        }

        _log.Warning(exception, "{Message}", GenericErrorMessage);
        return ErrorResult(GenericErrorMessage, 500);
    }

    private static IEnumerable<Type> TypePath(Type type)
    {
        for (var current = type; current != typeof(object); current = current.BaseType!)
        {
            yield return current;
        }
    }

    internal static readonly Dictionary<Type, int> Table = new()
    {
        // Registry (CRUD + body reading).
        [typeof(WorkspaceNotFoundError)] = 404,
        [typeof(DuplicateEntryError)] = 409,
        [typeof(RegistryValidationError)] = 400,
        [typeof(Endpoints.WorkspaceEndpoints.MalformedJsonException)] = 400,
        // Supervision.
        [typeof(InstanceAlreadyRunningError)] = 409,
        [typeof(InstanceRunningDeleteRefusalError)] = 409,
        // Spawn failure: a bad interpreter, a missing script — the
        // Python OSError path the routes served as 409 (message
        // unchanged; the identifying name the routes added is kept in
        // the route's own wording where it applies).
        [typeof(System.ComponentModel.Win32Exception)] = 409,
        [typeof(System.IO.FileNotFoundException)] = 409,
        [typeof(InvalidOperationException)] = 409,
    };

    internal static IResult ErrorResult(string message, int statusCode) =>
        Results.Json(new { error = message }, statusCode: statusCode,
            contentType: Endpoints.WorkspaceEndpoints.JsonContentType);
}
