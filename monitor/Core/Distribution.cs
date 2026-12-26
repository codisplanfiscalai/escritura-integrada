using System.Globalization;
using System.IO.Compression;
using System.Security.Cryptography.X509Certificates;
using System.Text;
using System.Text.Json;
using System.Xml;
using System.Xml.Linq;
namespace Escriture.Monitor;

public static class Distribution
{
    public static readonly string[] Services = ["NF-e", "CT-e", "NFS-e", .. Regional.Services];
    static readonly TimeSpan Rest = TimeSpan.FromMinutes(70);
    static readonly TimeSpan NextPage = TimeSpan.FromSeconds(10);
    const int PageLimit = 32 * 1024 * 1024;
    public static HttpClient Open(X509Certificate2 cert)
    {
        var handler = new HttpClientHandler { AllowAutoRedirect = false, UseCookies = false, ClientCertificateOptions = ClientCertificateOption.Manual };
        handler.ClientCertificates.Add(cert);
        return new(handler) { Timeout = TimeSpan.FromSeconds(60) };
    }
    public static async Task<Page> Fetch(HttpClient client, string service, string taxId, string uf, long cursor, CancellationToken ct)
    {
        if (!Services.Contains(service)) throw new ArgumentException("Serviço fiscal desconhecido.");
        if (Regional.Services.Contains(service)) return await Regional.Fetch(client,service,taxId,uf,cursor,ct);
        bool nfse = service == "NFS-e", cte = service == "CT-e";
        if (nfse && !taxId.All(char.IsAsciiDigit)) throw new InvalidDataException("Consulta ADN requer inscrição numérica.");
        using var request = new HttpRequestMessage();
        if (nfse)
        {
            string field = taxId.Length == 11 ? "cpfConsulta" : "cnpjConsulta";
            request.RequestUri = new($"https://adn.nfse.gov.br/contribuintes/DFe/{cursor:D15}?{field}={Uri.EscapeDataString(taxId)}&lote=true");
        }
        else
        {
            string prefix = cte ? "cte" : "nfe", ws = cte ? "CTeDistribuicaoDFe" : "NFeDistribuicaoDFe";
            request.Method = HttpMethod.Post;
            request.RequestUri = new($"https://www1.{prefix}.fazenda.gov.br/{ws}/{ws}.asmx");
            XNamespace fiscal = "http://www.portalfiscal.inf.br/" + prefix, wsdl = fiscal.NamespaceName + "/wsdl/" + ws;
            XNamespace soap = "http://www.w3.org/2003/05/soap-envelope";
            string op = prefix + "DistDFeInteresse";
            var query = new XElement(fiscal+"distDFeInt", new XAttribute("versao", cte ? "1.00" : "1.01"),
                new XElement(fiscal+"tpAmb", "1"), new XElement(fiscal+"cUFAutor", uf),
                new XElement(fiscal+(taxId.Length == 11 ? "CPF" : "CNPJ"), taxId),
                new XElement(fiscal+"distNSU", new XElement(fiscal+"ultNSU", cursor.ToString("D15", CultureInfo.InvariantCulture))));
            var xml = new XElement(soap+"Envelope", new XElement(soap+"Body", new XElement(wsdl+op, new XElement(wsdl+(prefix+"DadosMsg"), query))));
            request.Content = new StringContent(xml.ToString(SaveOptions.DisableFormatting), Encoding.UTF8, "application/soap+xml");
            request.Content.Headers.ContentType!.Parameters.Add(new("action", "\"" + wsdl.NamespaceName + "/" + op + "\""));
        }
        using var response = await client.SendAsync(request, HttpCompletionOption.ResponseHeadersRead, ct);
        if (!nfse || (int)response.StatusCode != 404) response.EnsureSuccessStatusCode();
        using var stream = await response.Content.ReadAsStreamAsync(ct);
        var bytes = await Content.Read(stream, PageLimit, ct);
        if (nfse) return await ParseAdn(bytes, cursor, (int)response.StatusCode, ct);
        return await ParseSoap(bytes, service, cursor, ct);
    }
    internal static XDocument Xml(byte[] bytes)
    {
        using var stream = new MemoryStream(bytes);
        using var reader = XmlReader.Create(stream, new() { DtdProcessing = DtdProcessing.Prohibit, XmlResolver = null, MaxCharactersInDocument = PageLimit });
        return XDocument.Load(reader, LoadOptions.PreserveWhitespace);
    }
    internal static long Number(string? value)
    {
        if (!long.TryParse(value, NumberStyles.None, CultureInfo.InvariantCulture, out long n)) throw new InvalidDataException("NSU inválido.");
        return n;
    }
    static async Task<Document> Decode(string service, long nsu, string data, int remaining, CancellationToken ct)
    {
        using var source = new MemoryStream(Convert.FromBase64String(data));
        using var gzip = new GZipStream(source, CompressionMode.Decompress);
        var raw = await Content.Read(gzip, Math.Min(Content.Limit, remaining), ct);
        _ = Xml(raw);
        return new($"{service}_{nsu:D15}.xml", raw);
    }
    static async Task<Page> ParseSoap(byte[] bytes, string service, long cursor, CancellationToken ct)
    {
        XNamespace ns = "http://www.portalfiscal.inf.br/" + (service == "CT-e" ? "cte" : "nfe");
        var result = Xml(bytes).Descendants(ns+"retDistDFeInt").Single();
        if ((string?)result.Element(ns+"tpAmb") != "1") throw new InvalidDataException("Ambiente fiscal divergente.");
        string? status = (string?)result.Element(ns+"cStat");
        if (status is "137" or "656") return new(cursor, Rest, []);
        if (status != "138") throw new InvalidDataException($"Distribuição retornou cStat {status}.");
        long last = Number((string?)result.Element(ns+"ultNSU")), max = Number((string?)result.Element(ns+"maxNSU"));
        if (last <= cursor || max < last) throw new InvalidDataException("Sequência fiscal inconsistente.");
        var docs = new List<Document>();
        var seen = new HashSet<long>();
        int remaining = PageLimit;
        foreach (var node in result.Descendants(ns+"docZip"))
        {
            long id = Number((string?)node.Attribute("NSU"));
            if (id <= cursor || id > last || !seen.Add(id)) throw new InvalidDataException("NSU inesperado no lote.");
            var doc = await Decode(service, id, node.Value, remaining, ct);
            remaining -= doc.Data.Length;
            docs.Add(doc);
        }
        if (docs.Count == 0) throw new InvalidDataException("Lote fiscal vazio.");
        return new(last, last == max ? Rest : NextPage, docs);
    }
    static async Task<Page> ParseAdn(byte[] bytes, long cursor, int status, CancellationToken ct)
    {
        using var json = JsonDocument.Parse(bytes);
        var root = json.RootElement;
        string? processing = root.GetProperty("StatusProcessamento").GetString();
        if (root.GetProperty("TipoAmbiente").GetString() != "PRODUCAO") throw new InvalidDataException("Ambiente ADN divergente.");
        var codes = new List<string?>();
        foreach (var field in new[] { "Erros", "Alertas" })
            if (root.TryGetProperty(field, out var messages) && messages.ValueKind != JsonValueKind.Null)
                codes.AddRange(messages.EnumerateArray().Select(m => m.GetProperty("Codigo").GetString()));
        bool hasPackets = root.TryGetProperty("LoteDFe", out var packets) && packets.ValueKind == JsonValueKind.Array && packets.GetArrayLength() > 0;
        if (!hasPackets && codes.All(c => c == "E2220") && (status == 200 && processing == "NENHUM_DOCUMENTO_LOCALIZADO" ||
            status == 404 && codes.Count > 0 && processing is "REJEICAO" or "NENHUM_DOCUMENTO_LOCALIZADO")) return new(cursor, Rest, []);
        if (status != 200 || processing != "DOCUMENTOS_LOCALIZADOS" || !hasPackets || codes.Count > 0)
            throw new InvalidDataException("Lote ADN pendente de verificação.");
        var docs = new List<Document>();
        var seen = new HashSet<long>();
        int remaining = PageLimit;
        foreach (var packet in packets.EnumerateArray())
        {
            long id = Number(packet.GetProperty("NSU").ToString());
            if (id <= cursor || !seen.Add(id)) throw new InvalidDataException("NSU ADN inesperado.");
            var doc = await Decode("NFS-e", id, packet.GetProperty("ArquivoXml").GetString()!, remaining, ct);
            remaining -= doc.Data.Length;
            docs.Add(doc);
        }
        return new(seen.Max(), NextPage, docs);
    }
}
