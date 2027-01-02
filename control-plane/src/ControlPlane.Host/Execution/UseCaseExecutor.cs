using ControlPlane.Application.Supervision;
using ControlPlane.Application.Workspaces;

namespace ControlPlane.Host.Execution;

/// <summary>
/// The single seam through which endpoints invoke use cases: runs the
/// use case, returns its result untouched on success, and on failure
/// maps the exception through the global exception → status table to
/// an error <c>IResult</c> (<c>{"error": message}</c> with the mapped
/// status). Endpoints stay translate-only — no per-route try/catch
/// ladders; a route-specific error shape is a per-invocation
/// <see cref="Mapping"/> passed to the invocation, not a local catch.
///
/// Success shaping stays with the caller (the lambda returns its own
/// <c>IResult</c>); the executor's job is exactly: invoke, map
/// failures, nothing else. Unmapped exceptions are a 500 with a
/// generic message and a warning-level log carrying the exception
/// (never swallowed).
/// </summary>
public sealed class UseCaseExecutor
{
    /// <summary>The generic message every unmapped exception is served as.</summary>
    public const string GenericErrorMessage = "An unexpected error occurred.";

    private readonly ILog _log;

    public UseCaseExecutor(ILog log) => _log = log;

    /// <summary>
    /// Starts a fluent exception mapping for one invocation: the
    /// chained <c>On...</c> registrations build the route-specific
    /// translations, which the
    /// <see cref="ExecuteAsync(Func{Func{Task, IResult}}, Mapping)"/>
    /// overload consults BEFORE the global table.
    /// </summary>
    public Mapping MapException() => new();

    /// <summary>
    /// The shared spawn-failure mapping the launch routes use:
    /// <c>Win32Exception</c> / <c>FileNotFoundException</c> /
    /// <c>InvalidOperationException</c> (a failed spawn — bad
    /// interpreter, missing script) → 409 with the route-shaped
    /// launch-failure message naming the workspace, plus a warning
    /// log carrying the exception (the Python OSError path). The
    /// status also lives in the global table; this mapping owns the
    /// message shape and the log, keeping the route catch-free.
    /// </summary>
    public Mapping MapSpawnFailure(string workspaceId) =>
        MapException()
            .On<System.ComponentModel.Win32Exception>(
                exc => SpawnFailureResult(workspaceId, exc))
            .On<System.IO.FileNotFoundException>(
                exc => SpawnFailureResult(workspaceId, exc))
            .On<InvalidOperationException>(
                exc => SpawnFailureResult(workspaceId, exc))
            .OnLog(exc => _log.Warning(exc,
                "instance '{WorkspaceId}' spawn failed", workspaceId));

    private static IResult SpawnFailureResult(string workspaceId, Exception exc) =>
        ErrorResult($"Failed to launch instance '{workspaceId}': {exc.Message}", 409);

    /// <summary>
    /// Runs the use case and returns its result; on exception, maps it
    /// through <see cref="MapException(Exception)"/> to an error result.
    /// </summary>
    public IResult Execute(Func<IResult> useCase)
    {
        try
        {
            return useCase();
        }
        catch (Exception exc)
        {
            return MapException(exc);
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
            return MapException(exc);
        }
    }

    /// <summary>
    /// The async counterpart carrying an invocation's fluent
    /// <see cref="Mapping"/>: its registrations are consulted before
    /// the global table, so a route-specific error shape (and its log)
    /// travels with the mapping instead of a route-local catch.
    /// </summary>
    public async Task<IResult> ExecuteAsync(Func<Task<IResult>> useCase, Mapping mapping)
    {
        try
        {
            return await useCase();
        }
        catch (Exception exc)
        {
            return mapping.Apply(exc) ?? MapException(exc);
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
            return MapException(exc);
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
    internal IResult MapException(Exception exception)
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
        // Python OSError path served as 409. The route-shaped message
        // and warning log travel with the per-invocation mapping
        // (MapSpawnFailure); the table holds only the status.
        [typeof(System.ComponentModel.Win32Exception)] = 409,
        [typeof(System.IO.FileNotFoundException)] = 409,
        [typeof(InvalidOperationException)] = 409,
    };

    internal static IResult ErrorResult(string message, int statusCode) =>
        Results.Json(new { error = message }, statusCode: statusCode,
            contentType: Endpoints.WorkspaceEndpoints.JsonContentType);

    /// <summary>
    /// One invocation's exception mappings, built fluently at the
    /// route (or a shared helper) that needs a route-specific shape:
    /// each registration is a translation consulted BEFORE the global
    /// table, so the per-invocation shape wins without a route-level
    /// catch. <see cref="OnLog"/> registers the log line a matched
    /// exception travels with (the global path's unmapped-500 warning
    /// never fires for a mapped one). Later registrations are consulted
    /// before earlier ones.
    /// </summary>
    public sealed class Mapping
    {
        private readonly List<Registration> _registrations = [];
        private Action<Exception>? _onLog;

        /// <summary>
        /// Registers a translation for exceptions assignable to
        /// <typeparamref name="TException"/>.
        /// </summary>
        public Mapping On<TException>(Func<TException, IResult> translate)
            where TException : Exception =>
            // The predicate proves the type, so the cast inside the
            // translation is safe by construction.
            Register(exc => exc is TException, exc => translate((TException)exc));

        /// <summary>The predicate form of <see cref="On{TException}"/>.</summary>
        public Mapping Register(Func<Exception, bool> matches, Func<Exception, IResult> translate)
        {
            _registrations.Insert(0, new Registration(matches, translate));
            return this;
        }

        /// <summary>
        /// Registers the log a matched exception travels with; the
        /// closure captures whatever context the route needs (the
        /// structured-logging discipline lives at the log call site).
        /// </summary>
        public Mapping OnLog(Action<Exception> log)
        {
            _onLog = log;
            return this;
        }

        /// <summary>
        /// Applies the registrations to one exception; returns null
        /// when none claims it (the caller falls through to the global
        /// table).
        /// </summary>
        internal IResult? Apply(Exception exception)
        {
            foreach (var registration in _registrations)
            {
                if (!registration.Matches(exception))
                {
                    continue;
                }

                _onLog?.Invoke(exception);
                return registration.Translate(exception);
            }

            return null;
        }

        private readonly record struct Registration(
            Func<Exception, bool> Matches, Func<Exception, IResult> Translate);
    }
}