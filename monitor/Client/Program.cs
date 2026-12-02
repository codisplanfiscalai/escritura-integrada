using System.Runtime.InteropServices;
using System.Security.Cryptography.X509Certificates;
using System.Text;
using System.Text.Json;
using Escriture.Monitor;

if (OperatingSystem.IsWindows()) { Console.Error.WriteLine("Use o instalador Windows do Escriture Monitor."); return 2; }
const UnixFileMode PrivateFile = UnixFileMode.UserRead | UnixFileMode.UserWrite;
string? custom = Environment.GetEnvironmentVariable("ESCRITURE_MONITOR_DATA");
string userHome = Environment.GetFolderPath(Environment.SpecialFolder.UserProfile);
string? xdg = Environment.GetEnvironmentVariable("XDG_DATA_HOME");
string home = custom ?? (OperatingSystem.IsMacOS()
    ? Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.UserProfile), "Library/Application Support/EscritureMonitor")
    : Path.Combine(xdg != null && Path.IsPathFullyQualified(xdg) ? xdg : Path.Combine(userHome, ".local", "share"), "escriture-monitor"));
if (!Path.IsPathFullyQualified(home)) { Console.Error.WriteLine("O diretório de dados deve ser absoluto."); return 2; }
using var stop = new CancellationTokenSource();
Console.CancelKeyPress += (_,e) => { e.Cancel=true; stop.Cancel(); };
using var term = PosixSignalRegistration.Create(PosixSignal.SIGTERM, ctx => { ctx.Cancel=true; stop.Cancel(); });
var ct = stop.Token;
void Help() => Console.WriteLine("""
    Escriture Monitor
      vincular ORIGEM_HTTPS [PASTA ...]       Valida o token lido na entrada e cadastra a instalação
      listar                                 Lista os vínculos e seus identificadores
      pastas ID [PASTA ...]                   Define as pastas confirmadas neste computador
      certificado ID IMPRESSAO_DIGITAL       Seleciona o A1 da conta do serviço
      certificados                           Lista os A1 válidos com chave privada
      fila ID                                Mostra os arquivos e recibos recentes
      emitir-origem ID api|webhook|websocket NOME
      origens ID                             Lista as credenciais locais do ERP
      revogar-origem ID ORIGEM
      importar-fila ID CAMINHO/fila.db        Recupera a fila de uma instalação anterior do Sync
      porta NUMERO                           Define a porta local do ERP (padrão 61001)
      executar                               Inicia a coleta e a recepção local
      ciclo                                  Executa uma passagem de coleta e envio
    """);
if (args.Length == 0 || args[0] is "ajuda" or "--help" or "-h") { Help(); return 0; }
string config = Path.Combine(home, "empresas.json");
List<Connection> ReadProfiles() => File.Exists(config) ? JsonSerializer.Deserialize<List<Connection>>(File.ReadAllBytes(config))! : [];
string DbFile(Connection row) => Path.Combine(home, Content.Hash(Encoding.UTF8.GetBytes(row.Profile.Origin+"|"+row.Profile.Binding.Installation))+".db");
string Arg(int ix) => args.Length > ix && !string.IsNullOrWhiteSpace(args[ix]) ? args[ix] : throw new ArgumentException("Argumento ausente. Consulte escriture-monitor ajuda.");
string[] Paths(IEnumerable<string> supplied) => supplied.Select(p => Path.IsPathFullyQualified(p) && Directory.Exists(p)
    ? Path.GetFullPath(p) : throw new ArgumentException("Pasta absoluta inexistente: "+p)).Distinct(StringComparer.Ordinal).ToArray();
void WritePrivate(string path, byte[] value)
{
    string tmp = path + "." + Guid.NewGuid().ToString("N");
    try {
        using (var output = new FileStream(tmp, new FileStreamOptions { Mode=FileMode.CreateNew, Access=FileAccess.Write, UnixCreateMode=PrivateFile }))
        { output.Write(value); output.Flush(true); }
        File.Move(tmp,path,true);
    } finally { File.Delete(tmp); }
}
string Token()
{
    if (Console.IsInputRedirected) return Console.ReadLine()?.Trim() ?? "";
    Console.Error.Write("Token da instalação: ");
    var value = new StringBuilder();
    while (true) {
        var key=Console.ReadKey(true);
        if (key.Key == ConsoleKey.Enter) break;
        if (key.Key == ConsoleKey.Backspace) { if(value.Length>0) value.Length--; }
        else if (!char.IsControl(key.KeyChar)) value.Append(key.KeyChar);
    }
    Console.Error.WriteLine(); return value.ToString().Trim();
}
X509Certificate2 ChooseCertificate(string thumbprint)
{
    using var store = new X509Store(StoreName.My,StoreLocation.CurrentUser); store.Open(OpenFlags.ReadOnly);
    return store.Certificates.Find(X509FindType.FindByThumbprint,thumbprint,true).OfType<X509Certificate2>().FirstOrDefault(c=>c.HasPrivateKey)
        ?? throw new InvalidDataException("A1 indisponível na conta do serviço.");
}
async Task Run(bool once)
{
    using var lease = new FileStream(Path.Combine(home,"servico.lock"),FileMode.OpenOrCreate,FileAccess.Write,FileShare.None);
    var collector = new Collector(ChooseCertificate);
    await using var receiver = new LocalReceiver(Console.Error.WriteLine);
    do {
        var records = ReadProfiles();
        var installations = records.Select(c => new Installation(c.Profile,DbFile(c),()=>c.Token)).ToArray();
        await receiver.Configure(installations.Select(c=>c.QueueFile), LocalReceiver.Port(home), ct);
        await collector.Cycle(installations,Console.Error.WriteLine,ct);
        if (!once) await Task.Delay(TimeSpan.FromSeconds(15),ct);
    } while (!once && !ct.IsCancellationRequested);
}

try
{
    Directory.CreateDirectory(home,PrivateFile|UnixFileMode.UserExecute);
    if ((File.GetUnixFileMode(home) & (UnixFileMode.GroupRead|UnixFileMode.GroupWrite|UnixFileMode.GroupExecute|
        UnixFileMode.OtherRead|UnixFileMode.OtherWrite|UnixFileMode.OtherExecute)) != 0)
        throw new IOException("Restrinja o diretório de dados à conta do serviço (chmod 700).");
    string op=args[0];
    if (op is "executar" or "ciclo") { await Run(op=="ciclo"); return 0; }
    using var guard = new FileStream(Path.Combine(home,"config.lock"),FileMode.OpenOrCreate,FileAccess.Write,FileShare.None);
    var rows = ReadProfiles();
    Connection Selected()
    {
        var matches=rows.Where(r=>r.Profile.Binding.Installation==Arg(1)).ToArray();
        return matches.Length==1?matches[0]:throw new ArgumentException("Identificador da instalação ausente ou ambíguo.");
    }
    void Save() => WritePrivate(config,JsonSerializer.SerializeToUtf8Bytes(rows));
    switch (op)
    {
        case "listar":
            foreach (var row in rows) Console.WriteLine($"{row.Profile.Binding.Installation}  {row.Profile.Binding.TaxId}  {row.Profile.Origin}"); break;
        case "vincular":
            var key=Token();
            using (var api=new Gateway(Arg(1),key)) {
                var binding=await api.Identify(ct);
                var prior=rows.SingleOrDefault(r=>r.Profile.Binding==binding && Gateway.ParseOrigin(r.Profile.Origin)==api.Origin);
                string[] folders=args.Length>2 ? Paths(args.Skip(2)) : prior?.Profile.Folders ?? [];
                var profile=prior?.Profile ?? new Profile(api.Origin.AbsoluteUri,binding,folders,false,"",api.StateCode,[],false);
                rows.RemoveAll(r=>r==prior);
                rows.Add(new((api.Policy?.Apply(profile)??profile) with {Folders=folders},key)); Save();
                Console.WriteLine($"{api.CompanyName} • {binding.TaxId} • {binding.Installation}");
                if (api.Policy?.Folders?.Length > 0) Console.WriteLine("Pastas sugeridas pelo escritório: "+string.Join(", ",api.Policy.Folders));
            } break;
        case "pastas": case "certificado":
            var previous=Selected();
            var updated=op=="pastas"?previous.Profile with {Folders=Paths(args.Skip(2))}:previous.Profile with {Certificate=Arg(2)};
            if(op=="certificado") { using var certificate=ChooseCertificate(updated.Certificate); }
            rows[rows.IndexOf(previous)]=previous with {Profile=updated}; Save(); break;
        case "certificados":
            using (var store=new X509Store(StoreName.My,StoreLocation.CurrentUser)) {
                store.Open(OpenFlags.ReadOnly);
                foreach(var cert in store.Certificates) using(cert) if(cert.HasPrivateKey && cert.NotAfter>DateTime.Now && cert.NotBefore<=DateTime.Now)
                    Console.WriteLine(cert.Thumbprint+"  "+cert.GetNameInfo(X509NameType.SimpleName,false)); } break;
        case "porta":
            if(!int.TryParse(Arg(1),out int port) || port is <1024 or >65535) throw new ArgumentException("Informe uma porta entre 1024 e 65535.");
            WritePrivate(Path.Combine(home,"porta-local"),Encoding.ASCII.GetBytes(port.ToString())); break;
        case "fila": case "origens": case "emitir-origem": case "revogar-origem": case "importar-fila":
            var selected=Selected();
            using(var queue=new Queue(DbFile(selected))) {
                switch(op) {
                    case "fila": foreach(var line in queue.Recent()) Console.WriteLine(line); break;
                    case "origens": foreach(var s in queue.Sources()) Console.WriteLine($"{s.Id}  {s.Channel}  {s.Name}  {(s.Active?"ativa":"revogada")}"); break;
                    case "emitir-origem": Console.WriteLine(queue.IssueSource(Arg(3),Arg(2))); break;
                    case "revogar-origem": if(!queue.RevokeSource(Arg(2))) throw new ArgumentException("Origem indisponível."); break;
                    case "importar-fila": Console.WriteLine(queue.ImportSync(Arg(2),selected.Profile,ct)); break;
                }
            } break;
        default: Help(); return 2;
    }
    return 0;
}
catch (OperationCanceledException) when(ct.IsCancellationRequested) { return 0; }
catch (Exception ex) { Console.Error.WriteLine(ex.Message); return 1; }
sealed record Connection(Profile Profile, string Token);
