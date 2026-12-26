using System.Security.Cryptography;
using System.Text;
namespace Escriture.Monitor;

public sealed record LocalSource(string Id, string Name, string Channel, bool Active);
public sealed record LocalReceipt(string protocolo_local, string? protocolo_escritura, string? erro, string estado);
public sealed record LocalAccepted(string protocolo_local, string sha256, bool duplicado, string estado = "recebido_localmente");

public sealed partial class Queue
{
    public List<LocalSource> Sources()
    {
        using var cmd = Command("SELECT id,name,channel,active FROM local_sources ORDER BY name,id");
        using var rows = cmd.ExecuteReader();
        var result = new List<LocalSource>();
        while (rows.Read()) result.Add(new(rows.GetString(0), rows.GetString(1), rows.GetString(2), rows.GetBoolean(3)));
        return result;
    }

    public string IssueSource(string name, string channel)
    {
        if (string.IsNullOrWhiteSpace(name) || name.Length > 100 || channel is not ("api" or "webhook" or "websocket"))
            throw new ArgumentException("Informe um nome e escolha API, webhook ou WebSocket.");
        string token = Convert.ToHexStringLower(RandomNumberGenerator.GetBytes(32));
        Run("INSERT INTO local_sources(id,name,channel,digest) VALUES($p0,$p1,$p2,$p3)",
            Guid.NewGuid().ToString("N"), name.Trim(), channel, TokenHash(token));
        return token;
    }

    public bool RevokeSource(string id) => Run("UPDATE local_sources SET active=0 WHERE id=$p0 AND active=1", id) == 1;
    internal static string TokenHash(string token) => Content.Hash(Encoding.UTF8.GetBytes(token));
    internal List<(string Digest, string Channel)> ActiveCredentials()
    {
        using var cmd = Command("SELECT digest,channel FROM local_sources WHERE active=1");
        using var rows = cmd.ExecuteReader();
        var keys = new List<(string, string)>();
        while (rows.Read()) keys.Add((rows.GetString(0), rows.GetString(1)));
        return keys;
    }

    internal string? Source(string digest, string channel)
    {
        using var cmd = Command("SELECT id FROM local_sources WHERE digest=$p0 AND channel=$p1 AND active=1", digest, channel);
        return cmd.ExecuteScalar() as string;
    }

    internal LocalAccepted Capture(string digest, string channel, string name, byte[] bytes)
    {
        if (name.Length is < 1 or > 240 || name.Any(c => c < 32 || c is '/' or '\\') || bytes.Length == 0)
            throw new InvalidDataException("Nome ou conteúdo do arquivo inválido.");
        if (bytes.Length > Content.Limit) throw new IntakeFailure(413, "Arquivo superior a 8 MiB.");
        string hash = Content.Hash(bytes);
        using var tx = db.BeginTransaction();
        string id = Source(digest, channel) ?? throw new IntakeFailure(401, "Origem revogada.");
        using var exists = Command("SELECT EXISTS(SELECT 1 FROM files WHERE hash=$p0 AND state<>'svrs_only')", hash);
        bool known = (long)exists.ExecuteScalar()! == 1;
        if (!known)
        {
            using var used = Command("SELECT COALESCE(SUM(length(data)),0) FROM files WHERE hash<>$p0 AND (protocol='' OR EXISTS(SELECT 1 FROM nfce_key_deliveries d WHERE d.hash=files.hash AND d.state<>'available'))", hash);
            if ((long)used.ExecuteScalar()! + bytes.Length > 512L * 1024 * 1024)
                throw new IntakeFailure(507, "Fila cheia. Tente novamente após o envio ao Escritura.");
            StoreStandard(hash, name, bytes);
        }
        Run("INSERT OR IGNORE INTO local_captures(source,hash) VALUES($p0,$p1)", id, hash);
        tx.Commit();
        return new(hash, hash, known);
    }

    internal LocalReceipt? LocalStatus(string digest, string channel, string hash)
    {
        using var cmd = Command("""
            SELECT f.protocol,f.detail,f.state FROM files f
            JOIN local_captures c ON c.hash=f.hash JOIN local_sources s ON s.id=c.source
            WHERE f.hash=$p0 AND s.digest=$p1 AND s.channel=$p2 AND s.active=1
            """, hash, digest, channel);
        using var row = cmd.ExecuteReader();
        return row.Read() ? new(hash, row.GetString(0) is { Length: >0 } p ? p : null,
            row.GetString(1) is { Length: >0 } error ? error : null, row.GetString(2)) : null;
    }
}
