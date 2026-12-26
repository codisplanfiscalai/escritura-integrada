using System.Diagnostics;
using System.IO;
using System.Net.Http;
using System.Reflection;
using System.Security.Cryptography;
using System.Text;
using System.Text.Json;

namespace Escriture.Monitor.Desktop;

internal static class Updater
{
    static string Platform => Environment.Is64BitProcess ? "windows-x64" : "windows-x86";
    static string Feed => $"distribution/monitor/{Platform}/";
    public static void Report(string message)
    {
        try { File.WriteAllText(Path.Combine(Settings.InstallRoot,"atualizacao.log"),DateTimeOffset.Now+" "+message); }
        catch (IOException) { }
        catch (UnauthorizedAccessException) { }
    }
    public static async Task<int> Check()
    {
        // Program Files is writable only by administrators. User-editable profiles never supply an update source.
        string root = Settings.InstallRoot;
        string config = Path.Combine(root,"distribuicao.json");
        using var settings = JsonDocument.Parse(File.ReadAllBytes(config));
        var uri = new Uri(settings.RootElement.GetProperty("origin").GetString()!);
        if (uri.Scheme!="https" || uri.PathAndQuery!="/" || uri.Fragment!="" || uri.UserInfo!="") throw new InvalidDataException("Origem de atualização inválida.");
        string trust = Path.Combine(root,"distribuicao.pub");
        using var lease = new FileStream(Path.Combine(root,"atualizacao.lock"),FileMode.OpenOrCreate,FileAccess.ReadWrite,FileShare.None);
        using var client = new HttpClient(new HttpClientHandler {AllowAutoRedirect=false,UseCookies=false}) { BaseAddress=uri,Timeout=TimeSpan.FromMinutes(10) };
        using var cancel = new CancellationTokenSource(TimeSpan.FromMinutes(10));
        var ct = cancel.Token;
        using var meta = await client.GetAsync(Feed+"manifest",HttpCompletionOption.ResponseHeadersRead,ct);
        meta.EnsureSuccessStatusCode();
        using var input = await meta.Content.ReadAsStreamAsync(ct);
        using var envelope = JsonDocument.Parse(await Content.Read(input,16384,ct));
        string declared = envelope.RootElement.GetProperty("public_key").GetString()!;
        string pinned = File.Exists(trust) ? File.ReadAllText(trust).Trim() : settings.RootElement.GetProperty("public_key").GetString()!;
        if (pinned.Length==0)
        {
            // Standalone distribution can bootstrap only from the built-in canonical host over verified TLS.
            if (uri.AbsoluteUri!="https://escriture.codisplan.com.br/") throw new InvalidDataException("Distribuição sem chave pública.");
            pinned=declared;
        }
        if (declared!=pinned) throw new InvalidDataException("Chave de publicação divergente.");
        using var key=ECDsa.Create();
        key.ImportSubjectPublicKeyInfo(Convert.FromBase64String(pinned),out _);
        string manifest=envelope.RootElement.GetProperty("manifest").GetString()!;
        if (!key.VerifyData(Encoding.UTF8.GetBytes(manifest),Convert.FromBase64String(envelope.RootElement.GetProperty("signature").GetString()!),
            HashAlgorithmName.SHA256,DSASignatureFormat.Rfc3279DerSequence)) throw new InvalidDataException("Assinatura inválida.");
        using var document=JsonDocument.Parse(manifest);
        var row=document.RootElement;
        if(row.GetProperty("product").GetString()!="monitor" || row.GetProperty("platform").GetString()!=Platform)
            throw new InvalidDataException("Produto ou plataforma incompatível.");
        if(!File.Exists(trust)) { File.WriteAllText(trust+".tmp",pinned); File.Move(trust+".tmp",trust); }
        var version=Version.Parse(row.GetProperty("version").GetString()!);
        var local=Assembly.GetExecutingAssembly().GetName().Version!;
        if(version<=new Version(local.Major,local.Minor,local.Build)) { Report("Versão atual."); return 0; }
        long size=row.GetProperty("size").GetInt64();
        string hash=row.GetProperty("sha256").GetString()!;
        if(size is <=0 or >536870912 || !System.Text.RegularExpressions.Regex.IsMatch(hash,"^[a-f0-9]{64}$")) throw new InvalidDataException("Metadados inválidos.");
        string setup=Path.Combine(root,"update-"+hash+".exe");
        if (File.Exists(setup)) File.Delete(setup);
        try
        {
            using var response=await client.GetAsync(Feed+"packages/"+hash,HttpCompletionOption.ResponseHeadersRead,ct);
            response.EnsureSuccessStatusCode();
            using var raw=await response.Content.ReadAsStreamAsync(ct);
            using var sha=IncrementalHash.CreateHash(HashAlgorithmName.SHA256);
            using (var output=new FileStream(setup,FileMode.CreateNew,FileAccess.Write,FileShare.None))
            {
                byte[] part=new byte[65536];
                for(int n; (n=await raw.ReadAsync(part,ct))>0;)
                {
                    if(output.Length+n>size) throw new InvalidDataException("Pacote excede o tamanho assinado.");
                    await output.WriteAsync(part.AsMemory(0,n),ct); sha.AppendData(part,0,n);
                }
                if(output.Length!=size || Convert.ToHexStringLower(sha.GetHashAndReset())!=hash) throw new InvalidDataException("Pacote incompleto ou alterado.");
            }
            Report("Instalando "+version);
            Process.Start(new ProcessStartInfo(setup,"/S /ATUALIZACAO") {UseShellExecute=false})?.Dispose();
            return 0;
        }
        catch { File.Delete(setup); throw; }
    }
}
