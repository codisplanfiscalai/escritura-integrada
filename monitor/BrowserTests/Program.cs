// Controlled HTTPS fixture. The shipping Desktop constructor can only select the SVRS origin.
using System.IO;
using System.Net;
using System.Security.Cryptography;
using System.Security.Cryptography.X509Certificates;
using System.Text;
using System.Windows.Threading;
using Escriture.Monitor;
using Escriture.Monitor.Desktop;
using Microsoft.AspNetCore.Builder;
using Microsoft.AspNetCore.Hosting;
using Microsoft.AspNetCore.Http;
using Microsoft.AspNetCore.Server.Kestrel.Https;
using Microsoft.Extensions.Logging;

internal static class Program
{
    const string Unit = "11222333000181";
    static string Key()
    {
        string prefix = "292601" + Unit + "65001" + new string('0', 17) + "1";
        int sum = prefix.Reverse().Select((c,i)=>(c-'0')*(2+i%8)).Sum()%11;
        return prefix+(sum>1?11-sum:0);
    }
    static X509Certificate2 Issue(X509Certificate2 ca, string name, bool server)
    {
        using var key = RSA.Create(2048);
        var req = new CertificateRequest("CN="+name,key,HashAlgorithmName.SHA256,RSASignaturePadding.Pkcs1);
        req.CertificateExtensions.Add(new X509BasicConstraintsExtension(false,false,0,true));
        req.CertificateExtensions.Add(new X509KeyUsageExtension(X509KeyUsageFlags.DigitalSignature | X509KeyUsageFlags.KeyEncipherment,true));
        req.CertificateExtensions.Add(new X509EnhancedKeyUsageExtension(new OidCollection {new(server?"1.3.6.1.5.5.7.3.1":"1.3.6.1.5.5.7.3.2")},true));
        if(server) { var names=new SubjectAlternativeNameBuilder(); names.AddDnsName("localhost"); names.AddIpAddress(IPAddress.Loopback); req.CertificateExtensions.Add(names.Build()); }
        using var pub=req.Create(ca,DateTimeOffset.UtcNow.AddMinutes(-2),DateTimeOffset.UtcNow.AddHours(2),RandomNumberGenerator.GetBytes(16));
        using var withKey=pub.CopyWithPrivateKey(key);
        return X509CertificateLoader.LoadPkcs12(withKey.Export(X509ContentType.Pkcs12),null,
            X509KeyStorageFlags.UserKeySet | X509KeyStorageFlags.PersistKeySet);
    }
    [STAThread]
    public static int Main()
    {
        var dispatcher=Dispatcher.CurrentDispatcher;
        SynchronizationContext.SetSynchronizationContext(new DispatcherSynchronizationContext(dispatcher));
        int result=1;
        dispatcher.BeginInvoke(new Action(async () =>
        {
            try { await Run(dispatcher); result=0; }
            catch(Exception ex) { Console.Error.WriteLine(ex); }
            finally { dispatcher.InvokeShutdown(); }
        }));
        Dispatcher.Run();
        return result;
    }
    static async Task Run(Dispatcher ui)
    {
        string id=Guid.NewGuid().ToString("N"), key=Key();
        using var caKey=RSA.Create(2048);
        var req=new CertificateRequest("CN=Escriture loopback "+id,caKey,HashAlgorithmName.SHA256,RSASignaturePadding.Pkcs1);
        req.CertificateExtensions.Add(new X509BasicConstraintsExtension(true,false,0,true));
        req.CertificateExtensions.Add(new X509KeyUsageExtension(X509KeyUsageFlags.KeyCertSign,true));
        using var ca=req.CreateSelfSigned(DateTimeOffset.UtcNow.AddMinutes(-5),DateTimeOffset.UtcNow.AddHours(3));
        using var root=X509CertificateLoader.LoadCertificate(ca.RawData);
        using var server=Issue(ca,"localhost",true);
        using var client=Issue(ca,"Estacao de teste "+id,false);
        using var roots=new X509Store(StoreName.Root,StoreLocation.LocalMachine);
        using var personal=new X509Store(StoreName.My,StoreLocation.CurrentUser);
        roots.Open(OpenFlags.ReadWrite); personal.Open(OpenFlags.ReadWrite);
        // Never run this fixture against the portal or a user's installed profiles.
        roots.Add(root);
        try
        {
            personal.Add(client);
            var builder=WebApplication.CreateBuilder();
            builder.Logging.ClearProviders();
            builder.Logging.AddSimpleConsole();
            builder.Logging.SetMinimumLevel(LogLevel.Warning);
            builder.WebHost.ConfigureKestrel(k=>k.Listen(IPAddress.Loopback,0,o=>o.UseHttps(new HttpsConnectionAdapterOptions
            {
                ServerCertificate=server, ClientCertificateMode=ClientCertificateMode.RequireCertificate,
                ClientCertificateValidation=(c,_,_)=>c.RawData.AsSpan().SequenceEqual(client.RawData)
            })));
            await using var site=builder.Build();
            var raw=Encoding.UTF8.GetBytes($"<?xml version=\"1.0\"?><nfeProc xmlns=\"http://www.portalfiscal.inf.br/nfe\" versao=\"4.00\"><NFe><infNFe Id=\"NFe{key}\" versao=\"4.00\"><ide><mod>65</mod><tpAmb>1</tpAmb><dhEmi>2026-01-03T15:00:00-03:00</dhEmi></ide><emit><CNPJ>{Unit}</CNPJ></emit></infNFe></NFe><protNFe><infProt><tpAmb>1</tpAmb><chNFe>{key}</chNFe><cStat>100</cStat><nProt>123</nProt></infProt></protNFe></nfeProc>");
            string csrf=Guid.NewGuid().ToString("N"); int received=0; string mode="attachment";
            site.MapGet("/start",(HttpContext c)=>{
                c.Response.Cookies.Append("session",csrf,new CookieOptions { Secure=true, HttpOnly=true });
                return Results.Content($"<form method='post' action='/consulta-local'><input id='ChaveAcessoDfe' name='k'><input type='hidden' name='nonce' value='{csrf}'><button type='submit' class='btn-primary'>Consultar</button></form>","text/html");
            });
            site.MapPost("/consulta-local",async (HttpContext c)=>{
                var f=await c.Request.ReadFormAsync();
                if (f["k"]!=key || f["nonce"]!=csrf || c.Request.Cookies["session"]!=csrf) return Results.BadRequest();
                return Results.Content("<a id='btnExportar' href='/documento-local'>Baixar XML</a>","text/html");
            });
            site.MapGet("/documento-local",async (HttpContext c)=>{
                if (c.Connection.ClientCertificate?.Thumbprint!=client.Thumbprint || c.Request.Cookies["session"]!=csrf)
                { c.Response.StatusCode=403; return; }
                Interlocked.Increment(ref received);
                c.Response.ContentType="application/xml";
                if (mode!="inline") c.Response.Headers.ContentDisposition="attachment; filename=nota.xml";
                c.Response.ContentLength=raw.Length;
                if (mode=="interrupted")
                {
                    await c.Response.Body.WriteAsync(raw.AsMemory(0,raw.Length/2));
                    await c.Response.Body.FlushAsync();
                    c.Abort();
                    return;
                }
                await c.Response.Body.WriteAsync(raw);
            });
            await site.StartAsync();
            using var clientHandler = new System.Net.Http.HttpClientHandler();
            clientHandler.ClientCertificates.Add(client);
            using var clientHttp = new System.Net.Http.HttpClient(clientHandler);
            using var handshake = await clientHttp.GetAsync(site.Urls.Single()+"/start");
            handshake.EnsureSuccessStatusCode();
            Console.WriteLine("HTTPS local e certificado de cliente aceitos pelo servidor de teste.");
            async Task<byte[]> Fetch(X509Certificate2 selected)
            {
                var session=new NfceBrowserSession(ui,id,new Uri(site.Urls.Single()+"/start"));
                using var timeout=new CancellationTokenSource(TimeSpan.FromMinutes(3));
                try { return await session.Obtain(new("",key,"2026-01",0,"",""),selected,timeout.Token); }
                finally
                {
                    var dir=Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),"Escriture","SVRS",id);
                    var receipt=Path.Combine(dir,"ultima-coleta.json");
                    if (File.Exists(receipt)) Console.WriteLine(mode+" "+File.ReadAllText(receipt));
                }
            }
            foreach (var delivery in new[]{"attachment","inline"})
            {
                mode=delivery;
                int before=received;
                var bytes=await Fetch(client);
                if (received!=before+1 || !bytes.AsSpan().SequenceEqual(raw)) throw new InvalidDataException("Original divergente: "+mode);
            }
            mode="wrong_certificate";
            try { await Fetch(server); throw new InvalidDataException("Certificado diferente foi aceito."); }
            catch (NfcePortalFailure e) when (e.Code=="nfce_certificate_unavailable") { }
            if (received!=2) throw new InvalidDataException("O servidor entregou bytes ao certificado divergente.");
            mode="interrupted";
            try { await Fetch(client); throw new InvalidDataException("Download interrompido foi aceito."); }
            catch (NfcePortalFailure e) when (e.Code is "nfce_portal_unavailable" or "nfce_invalid_original") { }
            if (received<3) throw new InvalidDataException("O teste não chegou à transferência interrompida.");
            Console.WriteLine("WebView2 Windows: mTLS, formulário com cookie/CSRF, anexo e XML inline íntegros. Certificado divergente e download interrompido recusados. SHA-256 "+Content.Hash(raw));
        }
        finally { personal.Remove(client); roots.Remove(root); }
    }
}
