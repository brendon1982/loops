using System.Net;
using System.Text;
using System.Text.Json;

namespace ControlPlane.ContractTests;

/// <summary>
/// Thin HTTP client over the control plane under test. Every response
/// keeps its raw body so assertions can check both status codes and
/// the exact wire shape (snake_case fields, message strings).
/// </summary>
public sealed class ControlPlaneClient
{
    private readonly HttpClient _http;

    public ControlPlaneClient(string baseUrl)
    {
        // Connection pooling off: the Python plane speaks HTTP/1.0 and
        // closes every connection after one response, so the pool only
        // ever hands out dead sockets — and .NET reuses a dead pooled
        // socket roughly every other request ("The response ended
        // prematurely"), which would make the suite's verdict depend on
        // the transport instead of the plane under test. The C# host
        // (Kestrel, HTTP/1.1) keeps working either way; per-request
        // connections keep both targets honest.
        _http = new HttpClient(new SocketsHttpHandler
        {
            PooledConnectionLifetime = TimeSpan.Zero,
            PooledConnectionIdleTimeout = TimeSpan.Zero,
        })
        {
            BaseAddress = new Uri(baseUrl),
        };
        _http.Timeout = TimeSpan.FromSeconds(10);
    }

    public record Response(HttpStatusCode Status, string Body, Dictionary<string, string> Headers)
    {
        public JsonDocument Json => JsonDocument.Parse(Body);
    }

    /// <summary>GET with a browser-style <c>Origin</c> request header: only
    /// such requests trigger the plane's CORS machinery, so the
    /// CORS-scoping assertions must send one to be meaningful.</summary>
    public Task<Response> GetFromOrigin(string path, string origin = "http://example.test")
        => SendAsync(HttpMethod.Get, path, body: null, origin);

    public Task<Response> Get(string path) => SendAsync(HttpMethod.Get, path, body: null);

    public Task<Response> Delete(string path) => SendAsync(HttpMethod.Delete, path, body: null);

    public Task<Response> Post(string path, string json) =>
        SendAsync(HttpMethod.Post, path, json);

    public Task<Response> Put(string path, string json) =>
        SendAsync(HttpMethod.Put, path, json);

    private async Task<Response> SendAsync(HttpMethod method, string path, string? body,
        string? origin = null)
    {
        using var request = new HttpRequestMessage(method, path);
        if (origin is not null)
        {
            request.Headers.TryAddWithoutValidation("Origin", origin);
        }
        if (body is not null)
        {
            request.Content = new StringContent(body, Encoding.UTF8, "application/json");
        }

        using var response = await _http.SendAsync(request);
        var headers = response.Headers
            .Where(h => h.Key.StartsWith("Access-Control", StringComparison.OrdinalIgnoreCase))
            .ToDictionary(h => h.Key, h => string.Join(",", h.Value));
        return new Response(response.StatusCode, await response.Content.ReadAsStringAsync(), headers);
    }
}