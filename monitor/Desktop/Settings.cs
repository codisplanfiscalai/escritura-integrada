using System.IO;
using System.Security.Cryptography;
using System.Security.Cryptography.X509Certificates;
using System.Text;
using System.Text.Json;

namespace Escriture.Monitor.Desktop;

public sealed record Saved(Profile Profile, string Secret)
{
    public string Token() => Encoding.UTF8.GetString(ProtectedData.Unprotect(Convert.FromBase64String(Secret), null, DataProtectionScope.CurrentUser));
    public static Saved Create(Profile profile, string token) => new(profile, Convert.ToBase64String(
        ProtectedData.Protect(Encoding.UTF8.GetBytes(token), null, DataProtectionScope.CurrentUser)));
    public override string ToString() => Profile.Binding.TaxId + " • " + new Uri(Profile.Origin).Host;
    public string Key => Content.Hash(Encoding.UTF8.GetBytes(Profile.Origin + "|" + Profile.Binding));
}
public sealed record CertificateOption(string Thumbprint, string Label);
public static class Settings
{
    public static readonly string Home = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "Escriture", "Monitor");
    static readonly string FileName = Path.Combine(Home, "empresas.json");
    public static List<Saved> Load()
    {
        Directory.CreateDirectory(Home);
        return File.Exists(FileName) ? JsonSerializer.Deserialize<List<Saved>>(File.ReadAllBytes(FileName))! : [];
    }
    public static void Save(List<Saved> rows)
    {
        File.WriteAllBytes(FileName + ".tmp", JsonSerializer.SerializeToUtf8Bytes(rows));
        File.Move(FileName + ".tmp", FileName, true);
    }
    public static List<CertificateOption> Certificates()
    {
        using var store = new X509Store(StoreName.My, StoreLocation.CurrentUser);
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
        using var store = new X509Store(StoreName.My, StoreLocation.CurrentUser);
        store.Open(OpenFlags.ReadOnly);
        return store.Certificates.Find(X509FindType.FindByThumbprint, thumbprint, true).OfType<X509Certificate2>().FirstOrDefault(c => c.HasPrivateKey)
            ?? throw new InvalidDataException("Certificado indisponível, vencido ou sem chave privada.");
    }
}
