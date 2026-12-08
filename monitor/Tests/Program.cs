using Escriture.Monitor;
using System.IO.Compression;
using System.Net;
using System.Security.Cryptography;
using System.Security.Cryptography.X509Certificates;
using System.Security.Cryptography.Xml;
using System.Text;
using System.Xml;
using System.Xml.Linq;

static void Assert(bool ok, string message) { if (!ok) throw new Exception(message); }
var ct = CancellationToken.None;
string temp = Directory.CreateTempSubdirectory("escriture-test").FullName;
try
{
    if (args.Length > 0 && args[0] == "--https")
    {
        using var gateway = new Gateway(args[1], Environment.GetEnvironmentVariable("MONITOR_TEST_TOKEN")!);
        var binding = await gateway.Identify(ct);
        Assert((await gateway.FiscalStatus(binding, ct)).GetProperty("NF-e").GetProperty("enabled").GetBoolean() == false,"política inicial");
        byte[] original = File.ReadAllBytes(args[2]);
        string input = Directory.CreateDirectory(Path.Combine(temp, "entrada")).FullName;
        string source = Path.Combine(input, "nota.xml");
        File.WriteAllBytes(source, original);
        string archive = Path.Combine(input, "arquivo.zip");
        using (var zipInput = ZipFile.Open(archive, ZipArchiveMode.Create))
        using (var part = zipInput.CreateEntry("repetida.xml").Open()) part.Write(original);
        foreach (string file in new[] {source, archive}) File.SetLastWriteTimeUtc(file, DateTime.UtcNow.AddMinutes(-2));
        string database = Path.Combine(temp, "entrega.db");
        var capture = new Profile(args[1], binding, [input], false, "", "35", [], false);
        using (var offline = new Queue(database))
        {
            await new Folders().Scan(capture, offline, msg => throw new Exception(msg), ct);
            Assert(offline.Recent().Count == 1, "uma pendência para o XML e o ZIP");
            // Perda da resposta após a aceitação, antes de gravar o protocolo local.
            var pending = offline.Next()!;
            var protocol = await gateway.Send(pending, binding, ct);
            using var reopened = new Queue(database);
            Assert(await gateway.Send(reopened.Next()!, binding, ct) == protocol, "protocolo após reiniciar");
            reopened.Sent(pending, protocol);
        }
        using var q = new Queue(database);
        string state = "";
        for (int i = 0; i < 380 && state != "concluido"; i++)
        {
            if (q.Next() is Item due)
            {
                state = await gateway.Receipt(due, binding, ct);
                q.Checked(due, state);
            }
            if (state != "concluido") await Task.Delay(250);
        }
        Assert(state == "concluido" && q.Next() == null && original.SequenceEqual(File.ReadAllBytes(source)), "Recibo final e original íntegro: "+state);
        Console.WriteLine("HTTPS: pasta e ZIP, reabertura da fila, reenvio idempotente e recibo final.");
        return;
    }
    var profile = new Profile("https://escriture.example/",new(1,"12345678000195","test"),[temp],true,"","35",[],true);
    using (var monitor = new Gateway("https://escriture.example", "fixture", new Mock(req =>
    {
        Assert(req.RequestUri!.AbsolutePath == "/integrations/v1/monitor/binding", "rota do Monitor");
        return Task.FromResult<HttpContent>(new StringContent("""{"company_name":"Empresa fictícia","uf":"29","company_id":1,"establishment":"12345678000195","installation_id":"test","monitor_settings":{"mode":"local","services":["NF-e"],"science":false,"uf":"29","folders":["C:\\Fiscal"]},"registered_folders":null}"""));
    })))
    {
        Assert(await monitor.Identify(ct) == profile.Binding, "vínculo da política");
        var effective = monitor.Policy!.Apply(profile);
        Assert(effective.Managed && effective.Services.SequenceEqual(["NF-e"]) && effective.Uf=="29" && !effective.AutoScience, "política fiscal do portal");
        Assert(effective.Folders == profile.Folders && effective.Certificate == profile.Certificate, "acesso local preservado");
    }
    await NfceQueueTests.Run(temp, profile);
    await TransitionTests.Run(temp,profile);
    string path = Path.Combine(temp,"fila.db");
    using var queue = new Queue(path);
    var later = DateTimeOffset.UtcNow.AddMinutes(2);
    queue.PauseRemote(later);
    using (var restored = new Queue(path))
    {
        restored.PauseRemote(DateTimeOffset.UtcNow.AddSeconds(1));
        Assert(restored.ResumeAfter() == later.ToUnixTimeSeconds(), "Retry-After conservado ao reiniciar");
    }
    byte[] raw = "<nota/>"u8.ToArray();
    string xml = Path.Combine(temp,"nota.xml");
    File.WriteAllBytes(xml, raw);
    string zip = Path.Combine(temp,"pacote.zip");
    using (var package = ZipFile.Open(zip,ZipArchiveMode.Create))
    {
        using (var attachment = package.CreateEntry("pasta/relatorio.pdf").Open())
            attachment.Write(new byte[3 * 1024 * 1024]);
        using var stream = package.CreateEntry("pasta/duplicado.xml").Open(); stream.Write(raw);
    }
    foreach (var file in new[]{xml,zip}) File.SetLastWriteTimeUtc(file, DateTime.UtcNow.AddMinutes(-2));
    await new Folders().Scan(profile,queue,msg => throw new Exception(msg),ct);
    Assert(queue.Recent().Count == 1 && queue.Next()!.Data.SequenceEqual(raw), "deduplicação XML + ZIP");
    using (var reopened = new Queue(path)) Assert(reopened.Next()!.Hash == Content.Hash(raw),"fila após reiniciar");
    Assert(File.Exists(xml) && File.Exists(zip),"originais");
    string limitDir = Directory.CreateDirectory(Path.Combine(temp, "teste-limite")).FullName;
    string larger = Path.Combine(limitDir, "anexos.zip");
    using (var package = ZipFile.Open(larger, ZipArchiveMode.Create))
    {
        var block = new byte[1024 * 1024];
        foreach (var name in new[]{"a.pdf","b.pdf"})
        {
            using var part = package.CreateEntry(name, CompressionLevel.Fastest).Open();
            for (int i=0; i<32; i++) part.Write(block);
        }
        using var over = package.CreateEntry("excedente.xml").Open(); over.Write(raw);
    }
    File.SetLastWriteTimeUtc(larger,DateTime.UtcNow.AddMinutes(-2));
    var warnings = new List<string>();
    await new Folders().Scan(profile with {Folders=[limitDir]},queue,warnings.Add,ct);
    Assert(warnings.Count==1 && warnings[0].Contains("limite") && queue.Recent().Count==1, "anexos contam para o limite acumulado sem entrar na fila");

    bool failed=false;
    try { queue.SavePage("CT-e",new(8,TimeSpan.Zero,[new("nova.xml",[1]),new("vazio.xml",[])])); }
    catch (InvalidDataException) { failed=true; }
    Assert(failed && queue.Position("CT-e").cursor == 0 && queue.Recent().Count == 1,"lote atômico");
    string keyBody = "3526119876543200019855001000000001100000000";
    int sum=0;
    for(int i=42;i>=0;i--) sum+=(keyBody[i]-'0')*(2+(42-i)%8);
    string access=keyBody + (sum%11<2 ? 0 : 11-sum%11);
    var summary = new XElement(Science.Ns+"resNFe",new XElement(Science.Ns+"chNFe",access),
        new XElement(Science.Ns+"CNPJ",access.Substring(6,14)),new XElement(Science.Ns+"cSitNFe","1"),
        new XElement(Science.Ns+"dhRecbto",DateTimeOffset.Now.ToString("o")));
    var doc = new Document("resumo.xml",Encoding.UTF8.GetBytes(summary.ToString()));
    string compressed;
    using (var buffer=new MemoryStream())
    {
        using(var gzip=new GZipStream(buffer,CompressionMode.Compress,true)) gzip.Write(doc.Data);
        compressed=Convert.ToBase64String(buffer.ToArray());
    }
    using var dist = new HttpClient(new Mock(async req =>
    {
        var query=XDocument.Parse(await req.Content!.ReadAsStringAsync());
        Assert(query.Descendants(Science.Ns+"ultNSU").Single().Value=="000000000000000","cursor inicial");
        return new StringContent($"<retDistDFeInt xmlns='{Science.Ns}'><tpAmb>1</tpAmb><cStat>138</cStat><ultNSU>2</ultNSU><maxNSU>3</maxNSU><loteDistDFeInt><docZip NSU='2'>{compressed}</docZip></loteDistDFeInt></retDistDFeInt>");
    }));
    var page=await Distribution.Fetch(dist,"NF-e",profile.Binding.TaxId,"35",0,ct);
    Assert(page.Documents.Single().Data.SequenceEqual(doc.Data),"XML DF-e íntegro");
    queue.SavePage("NF-e",page,profile.Binding.TaxId,false);
    Assert(queue.NextScience()==null,"ciência desligada");
    queue.SavePage("NF-e",page,profile.Binding.TaxId,true);
    Assert(queue.NextScience()==access && queue.Position("NF-e").cursor==2,"ciência habilitada");
    foreach (string service in new[]{"CT-e","NFS-e"}.Concat(Regional.Services))
    {
        using var remote = new HttpClient(new Mock(async req =>
        {
            if(service == "NFS-e")
            {
                Assert(req.Method == HttpMethod.Get && req.RequestUri!.Query.Contains("cnpjConsulta=" + profile.Binding.TaxId),"alvo ADN");
                return new StringContent(System.Text.Json.JsonSerializer.Serialize(new { TipoAmbiente="PRODUCAO", StatusProcessamento="DOCUMENTOS_LOCALIZADOS",
                    LoteDFe=new[]{new {NSU=4,ArquivoXml=compressed}} }));
            }
            var body=XDocument.Parse(await req.Content!.ReadAsStringAsync());
            Assert(body.Descendants().Any(n=>n.Name.LocalName=="CNPJ" && n.Value==profile.Binding.TaxId),"empresa SOAP");
            if(service=="CT-e") return new StringContent("<retDistDFeInt xmlns='http://www.portalfiscal.inf.br/cte'><tpAmb>1</tpAmb><cStat>137</cStat></retDistDFeInt>");
            bool sc=service=="SC NF-e", cte=service=="RS CT-e";
            XNamespace ns=sc?"http://www.satnfe.sef.sc.gov.br/ws/distribuicao-v2":"http://www.portalfiscal.inf.br/"+(cte?"cte":"nfe");
            return new StringContent(new XElement(ns+(sc?"retDistNFeSC":cte?"retDistCTeRS":"retDistNFeRS"),
                new XElement(ns+"cStat","117"),new XElement(ns+"tpAmb","1")).ToString());
        }));
        var result=await Distribution.Fetch(remote,service,profile.Binding.TaxId,service=="SC NF-e"?"42":"43",0,ct);
        Assert(service=="NFS-e" ? result.Documents.Count==1 && result.Cursor==4 : result.Documents.Count==0,"distribuição "+service);
    }
    using var rsa=RSA.Create(2048);
    var csr=new CertificateRequest("CN=Fixture",rsa,HashAlgorithmName.SHA256,RSASignaturePadding.Pkcs1);
    using var cert=csr.CreateSelfSigned(DateTimeOffset.UtcNow.AddDays(-1),DateTimeOffset.UtcNow.AddDays(1));
    var prepared=Science.Prepare(cert,access,profile.Binding.TaxId,DateTimeOffset.Now);
    using var sefaz=new HttpClient(new Mock(async req =>
    {
        var body=new XmlDocument{PreserveWhitespace=true};
        body.LoadXml(await req.Content!.ReadAsStringAsync());
        var signature=new SignedXml(body);
        signature.LoadXml((XmlElement)body.GetElementsByTagName("Signature",SignedXml.XmlDsigNamespaceUrl)[0]!);
        Assert(signature.CheckSignature(cert,true),"assinatura no SOAP");
        Assert(body.GetElementsByTagName("tpEvento",Science.Ns.NamespaceName)[0]!.InnerText=="210210","somente ciência");
        return new StringContent($"<retEnvEvento xmlns='{Science.Ns}'><tpAmb>1</tpAmb><idLote>{prepared.Lot}</idLote><cStat>128</cStat><retEvento><infEvento><tpAmb>1</tpAmb><chNFe>{access}</chNFe><cStat>135</cStat><tpEvento>210210</tpEvento><nSeqEvento>1</nSeqEvento><nProt>123456789012345</nProt><dhRegEvento>{DateTimeOffset.Now:o}</dhRegEvento></infEvento></retEvento></retEnvEvento>");
    }));
    queue.MarkSending(prepared);
    Assert(queue.NextScience()==null,"sem reenvio cego");
    var reply=await Science.Send(sefaz,prepared,ct);
    queue.FinishScience(access,reply.State,reply.Receipt);
    Assert(reply.State=="registrada" && reply.Receipt!=null && queue.NextScience()==null,"protocolo da ciência");
    Console.WriteLine("Pastas, ZIP, persistência, transação, distribuição, parâmetro, assinatura e recibo OK.");
}
finally { Microsoft.Data.Sqlite.SqliteConnection.ClearAllPools(); Directory.Delete(temp,true); }

sealed class Mock(Func<HttpRequestMessage,Task<HttpContent>> handle) : HttpMessageHandler
{
    protected override async Task<HttpResponseMessage> SendAsync(HttpRequestMessage req,CancellationToken ct) =>
        new(HttpStatusCode.OK){Content=await handle(req)};
}
