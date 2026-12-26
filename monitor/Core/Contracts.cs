using System.Net.Http.Headers;
using System.Security.Cryptography;
using System.Text.Json;
using System.Text.RegularExpressions;

namespace Escriture.Monitor;

public sealed record Binding(int Company, string TaxId, string Installation);
public sealed record Profile(string Origin, Binding Binding, string[] Folders, bool Local, string Certificate, string Uf, string[] Services, bool AutoScience = true, bool Managed = false);
public sealed record NfcePolicy(bool Enabled);
public sealed record MonitorPolicy(string Mode, string[] Services, string Uf, bool Science, string[]? Folders,
    [property: System.Text.Json.Serialization.JsonPropertyName("nfce_ba_svrs")] NfcePolicy? Nfce = null)
{
    public Profile Apply(Profile profile) => profile with { Local = Mode == "local", Services = Services, Uf = Uf, AutoScience = Science, Managed = true };
}
public sealed record Item(string Hash, string Name, byte[] Data, string Protocol);
public sealed record Document(string Name, byte[] Data);
public sealed record Page(long Cursor, TimeSpan Delay, List<Document> Documents);
public static class Content
{
    public const int Limit = 8 * 1024 * 1024;
    public static string Hash(byte[] bytes) => Convert.ToHexStringLower(SHA256.HashData(bytes));
    public static async Task<byte[]> Read(Stream stream, int limit, CancellationToken ct)
    {
        using var buffer = new MemoryStream();
        await CopyBounded(stream, buffer, limit, ct);
        return buffer.ToArray();
    }

    internal static async Task<int> CopyBounded(Stream input, Stream output, int limit, CancellationToken ct)
    {
        byte[] part = new byte[32768];
        int total = 0, n;
        while ((n = await input.ReadAsync(part, ct)) > 0)
        {
            if (n > limit - total) throw new InvalidDataException("Conteúdo excede o limite de tamanho.");
            output.Write(part, 0, n);
            total += n;
        }
        return total;
    }
}

public sealed class Backoff(DateTimeOffset until) : HttpRequestException("O Escritura solicitou uma pausa até " + until.ToLocalTime().ToString("HH:mm:ss"))
{
    public DateTimeOffset Until { get; } = until;
}

public sealed partial class Gateway : IDisposable
{
    static readonly SocketsHttpHandler Transport = new()
    {
        AllowAutoRedirect = false, UseCookies = false,
        PooledConnectionLifetime = TimeSpan.FromMinutes(5), ConnectTimeout = TimeSpan.FromSeconds(10)
    };
    readonly HttpClient http;
    public Uri Origin { get; }
    public string CompanyName { get; private set; } = "";
    public string StateCode { get; private set; } = "";
    public MonitorPolicy? Policy { get; private set; }
    public bool BrowserValidation { get; private set; }
    public string[]? RegisteredFolders { get; private set; }
    public static Uri ParseOrigin(string address)
    {
        if (!Uri.TryCreate(address, UriKind.Absolute, out var uri) || uri.Scheme != "https" ||
            uri.UserInfo != "" || (uri.PathAndQuery != "/" && uri.PathAndQuery.TrimEnd('/') is not ("/integrations/v1/sync" or "/integrations/v1/monitor")) || uri.Fragment != "")
            throw new ArgumentException("Informe a origem HTTPS do Escriture, sem caminho.");
        return new Uri(uri.GetLeftPart(UriPartial.Authority));
    }
    public Gateway(string address, string token, HttpMessageHandler? handler = null)
    {
        Origin = ParseOrigin(address);
        http = new HttpClient(handler ?? Transport, disposeHandler: handler != null)
            { BaseAddress = new Uri(Origin, "integrations/v1/monitor/"), Timeout = TimeSpan.FromSeconds(45) };
        http.DefaultRequestHeaders.Authorization = new AuthenticationHeaderValue("Bearer", token);
    }
    async Task<JsonElement> Request(HttpRequestMessage request, CancellationToken ct)
    {
        using (request)
        using (var response = await http.SendAsync(request, HttpCompletionOption.ResponseHeadersRead, ct))
        {
            if ((int)response.StatusCode == 429)
            {
                var retry = response.Headers.RetryAfter;
                throw new Backoff(retry?.Date ?? DateTimeOffset.UtcNow.Add(retry?.Delta ?? TimeSpan.FromMinutes(1)));
            }
            response.EnsureSuccessStatusCode();
            using var body = await response.Content.ReadAsStreamAsync(ct);
            using var result = JsonDocument.Parse(await Content.Read(body, Content.Limit, ct));
            return result.RootElement.Clone();
        }
    }
    public async Task<Binding> Identify(CancellationToken ct)
    {
        var row = await Request(new(HttpMethod.Get, "binding"), ct);
        BrowserValidation = row.TryGetProperty("nfce_browser_validation_version",out var version) && version.TryGetInt32(out int v) && v==1;
        CompanyName = row.GetProperty("company_name").GetString() ?? "";
        StateCode = row.GetProperty("uf").GetString() ?? "";
        Policy = row.GetProperty("monitor_settings").Deserialize<MonitorPolicy>(JsonSerializerOptions.Web);
        RegisteredFolders = row.GetProperty("registered_folders").Deserialize<string[]>();
        return new(row.GetProperty("company_id").GetInt32(), row.GetProperty("establishment").GetString()!,
            row.GetProperty("installation_id").GetString()!);
    }
    public async Task ReportFolders(string[] folders, CancellationToken ct)
    {
        if (RegisteredFolders != null && RegisteredFolders.SequenceEqual(folders, Folders.PathComparer)) return;
        using var request = new HttpRequestMessage(HttpMethod.Post, "folders")
        {
            Content = System.Net.Http.Json.JsonContent.Create(new { folders, platform = OperatingSystem.IsWindows() ? "windows" : OperatingSystem.IsMacOS() ? "macos" : "linux" })
        };
        await Request(request, ct);
    }
    public async Task<JsonElement> FiscalStatus(Binding binding, CancellationToken ct)
    {
        var row = await Request(new(HttpMethod.Get, "fiscal"), ct);
        if (row.GetProperty("establishment").GetString() != binding.TaxId) throw new InvalidDataException("Estabelecimento fiscal divergente.");
        return row.GetProperty("services");
    }
    static void Check(JsonElement row, Binding binding, string sha, string field)
    {
        if (row.GetProperty("company_id").GetInt32() != binding.Company ||
            row.GetProperty("establishment").GetString() != binding.TaxId || row.GetProperty(field).GetString() != sha)
            throw new InvalidDataException("Recibo incompatível com a empresa ou com o conteúdo enviado.");
    }
    public async Task<string> Send(Item item, Binding binding, CancellationToken ct)
    {
        return await SendOriginal(item, binding, null, ct);
    }
    public Task<string> SendNfce(Item item, Binding binding, NfceReservation task, CancellationToken ct) => SendOriginal(item, binding, task, ct);
    async Task<string> SendOriginal(Item item, Binding binding, NfceReservation? task, CancellationToken ct)
    {
        var request = new HttpRequestMessage(HttpMethod.Post, "files?filename=" + Uri.EscapeDataString(item.Name));
        if (task != null)
        {
            request.Headers.Add("X-Escriture-Task-Id",task.Id);
            request.Headers.Add("X-Escriture-Lease-Generation",task.Generation.ToString(System.Globalization.CultureInfo.InvariantCulture));
            request.Headers.Add("X-Escriture-Lease-Token",task.Token);
        }
        request.Content = new ByteArrayContent(item.Data);
        request.Content.Headers.ContentType = new MediaTypeHeaderValue("application/octet-stream");
        var row = await Request(request, ct);
        Check(row, binding, item.Hash, "sha256");
        var protocol = row.GetProperty("protocol").GetString() ?? "";
        if (!Regex.IsMatch(protocol, "^[a-f0-9]{32}$")) throw new InvalidDataException("Protocolo inválido.");
        return protocol;
    }
    public async Task<string> Receipt(Item item, Binding binding, CancellationToken ct)
    {
        var row = await Request(new(HttpMethod.Get, "receipts/" + Uri.EscapeDataString(item.Protocol)), ct);
        Check(row, binding, item.Hash, "sha");
        if (row.GetProperty("protocol").GetString() != item.Protocol) throw new InvalidDataException("Protocolo divergente.");
        return row.GetProperty("state").GetString() switch
        {
            "fila" => "enviado", "concluido" => "concluido", "parcial" => "parcial", "revisao" => "revisao",
            _ => throw new InvalidDataException("Estado do recibo desconhecido.")
        };
    }
    public void Dispose() => http.Dispose();
}
