using System.Security.Cryptography;
using System.Security.Cryptography.X509Certificates;
using System.Security.Cryptography.Xml;
using System.Text;
using System.Text.RegularExpressions;
using System.Xml;
using System.Xml.Linq;
namespace Escriture.Monitor;

public sealed record ScienceTarget(string Key, long Until);
public sealed record Prepared(string Key, string Lot, XElement Event);
public static class Science
{
    public const string Code = "210210";
    public static readonly XNamespace Ns = "http://www.portalfiscal.inf.br/nfe";
    static readonly XNamespace Soap = "http://www.w3.org/2003/05/soap-envelope", Wsdl = Ns.NamespaceName + "/wsdl/NFeRecepcaoEvento4";
    static bool KeyValid(string key)
    {
        if (!Regex.IsMatch(key, "^[0-9]{6}[0-9A-Z]{12}[0-9]{26}$") || key.Substring(20,2) != "55") return false;
        int sum = 0;
        for (int i = 42; i >= 0; i--) sum += (key[i]-'0') * (2 + (42-i)%8);
        return key[43]-'0' == (sum%11 < 2 ? 0 : 11-sum%11);
    }
    // Only called on XML received directly from the bound national distribution.
    public static ScienceTarget? Target(XElement root, string taxId)
    {
        if (root.Name != Ns+"resNFe" || (string?)root.Element(Ns+"cSitNFe") != "1") return null;
        string key = (string?)root.Element(Ns+"chNFe") ?? "";
        string? issuer = (string?)root.Element(Ns+"CNPJ") ?? (string?)root.Element(Ns+"CPF");
        if (!KeyValid(key) || issuer == null || issuer == taxId || issuer.PadLeft(14,'0') != key.Substring(6,14) ||
            !DateTimeOffset.TryParse((string?)root.Element(Ns+"dhRecbto"), out var received)) return null;
        return new(key, received.AddDays(10).ToUnixTimeSeconds());
    }
    public static string? Supersedes(XElement root)
    {
        if (root.Name == Ns+"nfeProc")
            return (string?)root.Element(Ns+"protNFe")?.Element(Ns+"infProt")?.Element(Ns+"chNFe");
        var info = root.Name == Ns+"resEvento" ? root : root.Name == Ns+"procEventoNFe" ? root.Element(Ns+"retEvento")?.Element(Ns+"infEvento") : null;
        if (info == null || (string?)info.Element(Ns+"tpEvento") is not ("110111" or "210200" or Code or "210220" or "210240")) return null;
        return (string?)info.Element(Ns+"chNFe");
    }
    public static Prepared Prepare(X509Certificate2 cert, string key, string taxId, DateTimeOffset now)
    {
        if (!KeyValid(key)) throw new InvalidDataException("Chave de NF-e inválida.");
        string id = "ID" + Code + key + "01";
        var element = new XElement(Ns+"evento", new XAttribute("versao","1.00"),
            new XElement(Ns+"infEvento", new XAttribute("Id",id),
                new XElement(Ns+"cOrgao","91"), new XElement(Ns+"tpAmb","1"),
                new XElement(Ns+(taxId.Length == 11 ? "CPF" : "CNPJ"),taxId), new XElement(Ns+"chNFe",key),
                new XElement(Ns+"dhEvento",now.ToString("yyyy-MM-dd'T'HH:mm:sszzz")), new XElement(Ns+"tpEvento",Code),
                new XElement(Ns+"nSeqEvento","1"), new XElement(Ns+"verEvento","1.00"),
                new XElement(Ns+"detEvento",new XAttribute("versao","1.00"),new XElement(Ns+"descEvento","Ciencia da Operacao"))));
        var xml = new XmlDocument { PreserveWhitespace = true, XmlResolver = null };
        xml.LoadXml(element.ToString(SaveOptions.DisableFormatting));
        using var rsa = cert.GetRSAPrivateKey() ?? throw new InvalidDataException("O certificado precisa de chave RSA para assinar a ciência.");
        var signature = new SignedXml(xml) { SigningKey = rsa };
        signature.SignedInfo!.CanonicalizationMethod = SignedXml.XmlDsigC14NTransformUrl;
        signature.SignedInfo.SignatureMethod = SignedXml.XmlDsigRSASHA1Url;
        var reference = new Reference("#" + id) { DigestMethod = SignedXml.XmlDsigSHA1Url };
        reference.AddTransform(new XmlDsigEnvelopedSignatureTransform());
        reference.AddTransform(new XmlDsigC14NTransform());
        signature.AddReference(reference);
        signature.KeyInfo = new KeyInfo();
        signature.KeyInfo.AddClause(new KeyInfoX509Data(cert));
        signature.ComputeSignature();
        xml.DocumentElement!.AppendChild(xml.ImportNode(signature.GetXml(), true));
        return new(key, now.ToUnixTimeMilliseconds().ToString(), XElement.Parse(xml.OuterXml));
    }
    public static async Task<(string State, Document? Receipt)> Send(HttpClient client, Prepared prepared, CancellationToken ct)
    {
        var env = new XElement(Soap+"Envelope",new XElement(Soap+"Body",new XElement(Wsdl+"nfeDadosMsg",
            new XElement(Ns+"envEvento", new XAttribute("versao","1.00"), new XElement(Ns+"idLote",prepared.Lot), prepared.Event))));
        using var request = new HttpRequestMessage(HttpMethod.Post, "https://www.nfe.fazenda.gov.br/NFeRecepcaoEvento4/NFeRecepcaoEvento4.asmx");
        request.Content = new StringContent(env.ToString(SaveOptions.DisableFormatting), Encoding.UTF8, "application/soap+xml");
        request.Content.Headers.ContentType!.Parameters.Add(new("action", "\"" + Wsdl.NamespaceName + "/nfeRecepcaoEvento\""));
        using var response = await client.SendAsync(request, HttpCompletionOption.ResponseHeadersRead, ct);
        response.EnsureSuccessStatusCode();
        using var body = await response.Content.ReadAsStreamAsync(ct);
        using var data = new MemoryStream(await Content.Read(body, Content.Limit, ct));
        var batch = XDocument.Load(data).Descendants(Ns+"retEnvEvento").Single();
        if ((string?)batch.Element(Ns+"cStat") != "128" || (string?)batch.Element(Ns+"idLote") != prepared.Lot ||
            (string?)batch.Element(Ns+"tpAmb") != "1") throw new InvalidDataException("Lote da ciência sem confirmação.");
        var ret = batch.Elements(Ns+"retEvento").Single();
        var info = ret.Element(Ns+"infEvento")!;
        string? status = (string?)info.Element(Ns+"cStat");
        if (status is not ("135" or "136")) return ("verificar cStat " + status, null);
        if ((string?)info.Element(Ns+"tpAmb") != "1" || (string?)info.Element(Ns+"chNFe") != prepared.Key ||
            (string?)info.Element(Ns+"tpEvento") != Code || (string?)info.Element(Ns+"nSeqEvento") != "1" ||
            !Regex.IsMatch((string?)info.Element(Ns+"nProt") ?? "", "^[0-9]{15,17}$") ||
            !DateTimeOffset.TryParse((string?)info.Element(Ns+"dhRegEvento"), out _)) throw new InvalidDataException("Retorno da ciência divergente.");
        var result = new XElement(Ns+"procEventoNFe",new XAttribute("versao","1.00"), prepared.Event, ret);
        return (status == "135" ? "registrada" : "registrada sem vínculo",
            new(prepared.Key + "_ciencia.xml", Encoding.UTF8.GetBytes(result.ToString(SaveOptions.DisableFormatting))));
    }
}
