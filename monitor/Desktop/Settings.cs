using System.IO;
using System.Security.Cryptography;
using System.Security.Cryptography.X509Certificates;
using System.Text;
using System.Text.Json;

namespace Escriture.Monitor.Desktop;

public sealed record Saved(Profile Profile, string Secret)
{
    public string Token() => Encoding.UTF8.GetString(ProtectedData.Unprotect(Convert.FromBase64String(Secret), null, Settings.Scope));
    public static Saved Create(Profile profile, string token) => new(profile, Convert.ToBase64String(
        ProtectedData.Protect(Encoding.UTF8.GetBytes(token), null, Settings.Scope)));
    public string QueueFile => Path.Combine(Settings.Home, Key + ".db");
    public override string ToString() => Profile.Binding.TaxId + " • " + new Uri(Profile.Origin).Host;
    public string Key => Content.Hash(Encoding.UTF8.GetBytes(Profile.Origin + "|" + Profile.Binding));
}
public sealed record CertificateOption(string Thumbprint, string Label);
public static class Settings
{
    static string NativeRegistry(string path, string name, string fallback)
    {
        var view = Environment.Is64BitOperatingSystem ? Microsoft.Win32.RegistryView.Registry64 : Microsoft.Win32.RegistryView.Registry32;
        using var machine = Microsoft.Win32.RegistryKey.OpenBaseKey(Microsoft.Win32.RegistryHive.LocalMachine, view);
        using var key = machine.OpenSubKey(path);
        return key?.GetValue(name) as string ?? fallback;
    }
    public static string RegistryValue(string key, string fallback = "") => NativeRegistry(@"SOFTWARE\Escriture\Monitor", key, fallback);
    public static bool Dedicated => RegistryValue("AccountMode") == "dedicated";
    public static DataProtectionScope Scope => Dedicated ? DataProtectionScope.LocalMachine : DataProtectionScope.CurrentUser;
    public static StoreLocation CertStore => Dedicated ? StoreLocation.LocalMachine : StoreLocation.CurrentUser;
    public static readonly string InstallRoot = Path.Combine(
        NativeRegistry(@"SOFTWARE\Microsoft\Windows\CurrentVersion", "ProgramFilesDir", Environment.GetFolderPath(Environment.SpecialFolder.ProgramFiles)), "Escriture Monitor");
    public static bool Owner => RegistryValue("OperatorSid") == System.Security.Principal.WindowsIdentity.GetCurrent().User?.Value;
    public static string Origin => RegistryValue("Origin", "https://escriture.codisplan.com.br");
    static readonly string Legacy = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "Escriture", "Monitor");
    public static readonly string Home = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.CommonApplicationData), "EscritureMonitorData");
    public static async Task<FileStream> Lock(CancellationToken ct)
    {
        while (true)
        {
            ct.ThrowIfCancellationRequested();
            try { return new FileStream(Path.Combine(Home,"coleta.lock"), FileMode.OpenOrCreate, FileAccess.ReadWrite, FileShare.None); }
            catch (IOException ex) when ((ex.HResult & 65535) is 32 or 33) { await Task.Delay(150, ct); }
        }
    }
    public static void ImportPrevious()
    {
        string source = Path.Combine(Legacy, "empresas.json");
        if (File.Exists(FileName) || !File.Exists(source)) return;
        var imported = new List<Saved>();
        foreach (var previous in JsonSerializer.Deserialize<List<Saved>>(File.ReadAllBytes(source))!)
        {
            byte[] token = ProtectedData.Unprotect(Convert.FromBase64String(previous.Secret), null, DataProtectionScope.CurrentUser);
            try { imported.Add(Saved.Create(previous.Profile, Encoding.UTF8.GetString(token))); }
            finally { CryptographicOperations.ZeroMemory(token); }
            string oldDb = Path.Combine(Legacy, previous.Key + ".db");
            if (File.Exists(oldDb))
            {
                using var original = new Microsoft.Data.Sqlite.SqliteConnection(new Microsoft.Data.Sqlite.SqliteConnectionStringBuilder { DataSource=oldDb,Mode=Microsoft.Data.Sqlite.SqliteOpenMode.ReadOnly }.ToString());
                using var copy = new Microsoft.Data.Sqlite.SqliteConnection(new Microsoft.Data.Sqlite.SqliteConnectionStringBuilder { DataSource=Path.Combine(Home,previous.Key+".db") }.ToString());
                original.Open(); copy.Open(); original.BackupDatabase(copy);
            }
        }
        Save(imported);
    }
    static readonly string FileName = Path.Combine(Home, "empresas.json");
    public static string ReviewFile => Path.Combine(Home,"conferir-configuracao");
    sealed record Enrollment(string Origin, string Token, int Company, string TaxId, string Installation, string Uf);
    // Called under the collection lock, as the configured Windows identity.
    public static void ImportEnrollment()
    {
        string path = Path.Combine(Home, "vinculo-inicial.bin");
        if (!File.Exists(path)) return;
        byte[] payload = ProtectedData.Unprotect(File.ReadAllBytes(path), null, DataProtectionScope.LocalMachine);
        try
        {
            var initial = JsonSerializer.Deserialize<Enrollment>(payload) ?? throw new InvalidDataException("Vínculo inicial inválido.");
            var profile = new Profile(new Uri(initial.Origin).AbsoluteUri, new(initial.Company, initial.TaxId, initial.Installation),
                [], true, "", initial.Uf, []);
            var saved = Saved.Create(profile, initial.Token);
            var profiles = Load();
            if (!profiles.Any(p => p.Key == saved.Key)) { profiles.Add(saved); Save(profiles); }
            File.Delete(path);
        }
        finally { CryptographicOperations.ZeroMemory(payload); }
    }
    public static List<Saved> Load()
    {

        return File.Exists(FileName) ? JsonSerializer.Deserialize<List<Saved>>(File.ReadAllBytes(FileName))! : [];
    }
    public static void Save(List<Saved> rows)
    {
        File.WriteAllBytes(FileName + ".tmp", JsonSerializer.SerializeToUtf8Bytes(rows));
        File.Move(FileName + ".tmp", FileName, true);
    }
    public static List<CertificateOption> Certificates()
    {
        using var store = new X509Store(StoreName.My, CertStore);
        store.Open(OpenFlags.ReadOnly);
        var list = new List<CertificateOption>();
        foreach (var cert in store.Certificates)
        using (cert)
            if (cert.HasPrivateKey && cert.NotBefore <= DateTime.Now && cert.NotAfter >= DateTime.Now)
                list.Add(new(cert.Thumbprint, cert.GetNameInfo(X509NameType.SimpleName, false) + " • " + cert.NotAfter.ToShortDateString()));
        return list;
    }
    public static X509Certificate2 Certificate(string thumbprint)
    {
        using var store = new X509Store(StoreName.My, CertStore);
        store.Open(OpenFlags.ReadOnly);
        return store.Certificates.Find(X509FindType.FindByThumbprint, thumbprint, true).OfType<X509Certificate2>().FirstOrDefault(c => c.HasPrivateKey)
            ?? throw new InvalidDataException("Certificado indisponível, vencido ou sem chave privada.");
    }
}
