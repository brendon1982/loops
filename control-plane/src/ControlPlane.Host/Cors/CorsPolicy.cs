namespace ControlPlane.Host.Cors;

/// <summary>
/// The control plane's single CORS policy. <c>Access-Control-Allow-Origin: *</c>
/// is emitted on exactly the id-scoped read-only GET routes opted in
/// with <c>RequireCors</c> — registry ids are uuid4 and treated as
/// non-secret capabilities under the desktop loopback threat model
/// (the contract doc's CORS scoping):
///
/// 1. <c>GET /api/workspaces/&lt;id&gt;</c> — the identity read, and only
///    on a successful (200) response;
/// 2. <c>GET /api/workspaces/&lt;id&gt;/peers</c>;
/// 3. <c>GET /api/workspaces/&lt;id&gt;/events</c> — the SSE route.
///
/// Every other route (list/CRUD/drift/status/start/stop, shell,
/// static, and every error response) stays header-free: routes that
/// never opt in get no policy headers.
///
/// The per-route status scoping of route 1 ("200 only") is NOT the
/// middleware's: it applies its headers eagerly whenever the request
/// carries an <c>Origin</c> header — on mapped-404 responses alike,
/// and on the SSE route long before the handler has set a status. So
/// the identity route registers <see cref="ApplySuccessOnlyHeaders"/>
/// as a response-start callback, which re-applies the same value on a
/// 200 and stays silent otherwise; the error path (mapped by the
/// executor before anything is written) never registers the callback
/// at all, so its header-free shape holds regardless of Origin. Routes
/// 2 and 3 match the Python plane's shape — the header lands whatever
/// the status (the peers route sets it before its lookup; the SSE
/// stream writes it unconditionally).
/// </summary>
internal static class CorsPolicy
{
    /// <summary>The registered policy name the id-scoped routes opt into.</summary>
    internal const string IdScopedRead = "IdScopedRead";

    /// <summary>The policy's header name (also the wire header's name).</summary>
    internal const string OriginHeaderName = "Access-Control-Allow-Origin";

    /// <summary>The policy's value: any origin.</summary>
    internal const string OriginHeaderValue = "*";

    /// <summary>
    /// The success-only gate for the identity route (see the class
    /// doc). Registered with <c>Response.OnStarting</c>, not as a
    /// CORS pipeline callback: the middleware applies its policy
    /// headers before calling the next middleware, so a pipeline-level
    /// callback would see a never-set status on every response.
    /// Response-start callbacks run at the first write — by then a
    /// mapped error result carries its status — so the non-200 check
    /// keeps errors header-free while the middleware (which has
    /// already written the same value for Origin-carrying requests)
    /// stays byte-identical.
    /// </summary>
    internal static void ApplySuccessOnlyHeaders(HttpContext context)
    {
        if (context.Response.StatusCode == StatusCodes.Status200OK)
        {
            context.Response.Headers[OriginHeaderName] = OriginHeaderValue;
        }
    }
}