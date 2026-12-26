using System.Net;
using System.Net.WebSockets;
using System.Text.Json;
using Microsoft.AspNetCore.Builder;
using Microsoft.AspNetCore.Hosting;
using Microsoft.AspNetCore.Http;
using Microsoft.Extensions.Logging;

namespace Escriture.Monitor;
internal sealed class IntakeFailure(int status, string message) : Exception(message)
{
    internal int Status { get; } = status;
}

// One loopback listener serves all installations. Each token resolves to one queue and one channel.
public sealed class LocalReceiver(Action<string> report) : IAsyncDisposable
{
    const int EnvelopeLimit = ((Content.Limit + 2) / 3) * 4 + 2048;
    public const int DefaultPort = 61001;
    volatile Dictionary<(string Digest, string Channel), string?> routes = [];
    WebApplication? app;
    int boundPort;

    public static int Port(string home)
    {
        string file = Path.Combine(home, "porta-local");
        if (!File.Exists(file)) return DefaultPort;
        return int.TryParse(File.ReadAllText(file).Trim(), out int port) && port is >= 1024 and <= 65535
            ? port : throw new InvalidDataException("Porta local inválida (1024 a 65535).");
    }

    public async Task Configure(IEnumerable<string> queueFiles, int port, CancellationToken ct)
    {
        var next = new Dictionary<(string, string), string?>();
        foreach (string file in queueFiles.Distinct(Folders.PathComparer))
        {
            using var queue = new Queue(file);
            foreach (var key in queue.ActiveCredentials())
                if (!next.TryAdd(key, file)) next[key] = null;
        }
        routes = next;
        if (app != null && (port != boundPort || next.Count == 0)) await DisposeAsync();
        if (next.Count == 0 || app != null) return;
        var builder = WebApplication.CreateSlimBuilder(new WebApplicationOptions { Args = [] });
        builder.Logging.ClearProviders();
        builder.WebHost.ConfigureKestrel(options => {
            options.Listen(IPAddress.Loopback, port);
            options.Limits.MaxRequestBodySize = EnvelopeLimit;
            options.Limits.MaxConcurrentConnections = 16;
            options.Limits.MaxConcurrentUpgradedConnections = 8;
        });
        var server = builder.Build();
        server.UseWebSockets();
        server.MapPost("/v1/arquivos", ctx => Handle(ctx, "api"));
        server.MapGet("/v1/recibos/{hash}", ctx => Handle(ctx, "api"));
        server.MapPost("/webhooks/arquivos", ctx => Handle(ctx, "webhook"));
        server.MapGet("/webhooks/recibos/{hash}", ctx => Handle(ctx, "webhook"));
        server.MapGet("/v1/arquivos/ws", ctx => Handle(ctx, "websocket"));
        try
        {
            await server.StartAsync(ct);
            app = server; boundPort = port;
            report($"Recepção local em 127.0.0.1:{port}.");
        }
        catch (IOException ex)
        {
            await server.DisposeAsync();
            report($"Porta local {port} indisponível. Confira se o Sync antigo ainda a utiliza. {ex.Message}");
        }
    }

    async Task Handle(HttpContext ctx, string channel)
    {
        ctx.Response.Headers.CacheControl = "no-store";
        try
        {
            string auth = ctx.Request.Headers.Authorization.ToString();
            string token = auth.StartsWith("Bearer ", StringComparison.OrdinalIgnoreCase) ? auth[7..] :
                channel == "webhook" ? ctx.Request.Headers["X-Webhook-Token"].ToString() : "";
            if (token.Length is 0 or >128) throw new IntakeFailure(401, "Token local inválido.");
            string digest = Queue.TokenHash(token);
            if (!routes.TryGetValue((digest, channel), out string? file))
                throw new IntakeFailure(401, "Token local inválido.");
            if (file == null) throw new IntakeFailure(409, "Credencial local ambígua. Renove o token de origem.");
            using (var access = new Queue(file, false))
                if (access.Source(digest, channel) == null) throw new IntakeFailure(401, "Origem revogada.");
            if (channel == "websocket")
            {
                if (!ctx.WebSockets.IsWebSocketRequest) throw new IntakeFailure(400, "Informe uma conexão WebSocket.");
                using var socket = await ctx.WebSockets.AcceptWebSocketAsync();
                await Frames(socket, file, digest, ctx.RequestAborted);
                return;
            }
            if (ctx.Request.RouteValues["hash"] is string hash)
            {
                using var queue = new Queue(file, false);
                var result = queue.LocalStatus(digest, channel, hash) ?? throw new IntakeFailure(404, "Recibo indisponível.");
                await ctx.Response.WriteAsJsonAsync(result, ctx.RequestAborted);
                return;
            }
            string name = ctx.Request.Headers["X-File-Name"].FirstOrDefault() ?? ctx.Request.Query["filename"].ToString();
            bool envelope = channel == "webhook" && name.Length == 0 && ctx.Request.HasJsonContentType();
            int limit = envelope ? EnvelopeLimit : Content.Limit;
            if (ctx.Request.ContentLength > limit) throw new IntakeFailure(413, "Arquivo acima do limite.");
            byte[] bytes;
            try { bytes = await Content.Read(ctx.Request.Body, limit, ctx.RequestAborted); }
            catch (InvalidDataException) { throw new IntakeFailure(413, "Arquivo acima do limite."); }
            var doc = envelope ? Decode(bytes) : new Document(name, bytes);
            using var sink = new Queue(file, false);
            var accepted = sink.Capture(digest, channel, doc.Name, doc.Data);
            ctx.Response.StatusCode = 202;
            await ctx.Response.WriteAsJsonAsync(accepted, ctx.RequestAborted);
        }
        catch (Exception ex) when (!ctx.Response.HasStarted && !ctx.RequestAborted.IsCancellationRequested)
        {
            var (status, error) = Failure(ex);
            ctx.Response.StatusCode = status;
            await ctx.Response.WriteAsJsonAsync(new { error }, ctx.RequestAborted);
        }
    }

    static Document Decode(byte[] bytes)
    {
        using var json = JsonDocument.Parse(bytes);
        if (json.RootElement.ValueKind != JsonValueKind.Object ||
            !json.RootElement.TryGetProperty("filename", out var name) || name.ValueKind != JsonValueKind.String ||
            !json.RootElement.TryGetProperty("content_base64", out var raw) || raw.ValueKind != JsonValueKind.String ||
            !raw.TryGetBytesFromBase64(out var data)) throw new InvalidDataException("Envelope JSON inválido.");
        return new(name.GetString()!, data);
    }

    static (int, string) Failure(Exception ex) => ex switch
    {
        IntakeFailure e => (e.Status,e.Message),
        BadHttpRequestException e => (e.StatusCode,"Corpo da requisição inválido."),
        InvalidDataException or JsonException => (422,"Confira o nome e o conteúdo do arquivo."),
        _ => (503,"Armazenamento local indisponível.")
    };

    static async Task Frames(WebSocket socket, string file, string digest, CancellationToken ct)
    {
        byte[] block = new byte[32 * 1024];
        try
        {
            while (socket.State == WebSocketState.Open && !ct.IsCancellationRequested)
            {
                using var timeout = CancellationTokenSource.CreateLinkedTokenSource(ct);
                timeout.CancelAfter(TimeSpan.FromSeconds(60));
                using var body = new MemoryStream();
                WebSocketReceiveResult frame;
                do {
                    frame = await socket.ReceiveAsync(new ArraySegment<byte>(block), timeout.Token);
                    if (frame.MessageType == WebSocketMessageType.Close) {
                        await socket.CloseOutputAsync(WebSocketCloseStatus.NormalClosure, "", timeout.Token); return;
                    }
                    if (body.Length + frame.Count > EnvelopeLimit) {
                        await socket.CloseOutputAsync(WebSocketCloseStatus.MessageTooBig, "Arquivo acima do limite.", timeout.Token); return;
                    }
                    body.Write(block, 0, frame.Count);
                } while (!frame.EndOfMessage);
                int status = 202; object result;
                try {
                    if (frame.MessageType != WebSocketMessageType.Text) throw new IntakeFailure(422,"Envie JSON em mensagem de texto.");
                    var doc = Decode(body.ToArray());
                    using var queue = new Queue(file, false);
                    result = queue.Capture(digest, "websocket", doc.Name, doc.Data);
                }
                catch (Exception ex) {
                    var failure = Failure(ex); status = failure.Item1; result = new { error = failure.Item2 };
                }
                await socket.SendAsync(JsonSerializer.SerializeToUtf8Bytes(new { status, result }), WebSocketMessageType.Text, true, timeout.Token);
                if (status == 401) { await socket.CloseOutputAsync(WebSocketCloseStatus.PolicyViolation,"Origem revogada.",timeout.Token); return; }
            }
        }
        catch (OperationCanceledException) { socket.Abort(); }
        catch (WebSocketException) { socket.Abort(); }
    }

    public async ValueTask DisposeAsync()
    {
        if (app == null) return;
        var server = app; app = null;
        using var limit = new CancellationTokenSource(TimeSpan.FromSeconds(3));
        try { await server.StopAsync(limit.Token); }
        catch (OperationCanceledException) when (limit.IsCancellationRequested) { }
        finally { await server.DisposeAsync(); }
    }
}
