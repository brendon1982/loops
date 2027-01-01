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
        _http = new HttpClient { BaseAddress = new Uri(baseUrl) };
        _http.Timeout = TimeSpan.FromSeconds(10);
    }

    public record Response(HttpStatusCode Status, string Body, Dictionary<string, string> Headers)
    {
        public JsonDocument Json => JsonDocument.Parse(Body);
    }

    public Task<Response> Get(string path) => SendAsync(HttpMethod.Get, path, body: null);

    public Task<Response> Delete(string path) => SendAsync(HttpMethod.Delete, path, body: null);

    public Task<Response> Post(string path, string json) =>
        SendAsync(HttpMethod.Post, path, json);

    public Task<Response> Put(string path, string json) =>
        SendAsync(HttpMethod.Put, path, json);

    private async Task<Response> SendAsync(HttpMethod method, string path, string? body)
    {
        using var request = new HttpRequestMessage(method, path);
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