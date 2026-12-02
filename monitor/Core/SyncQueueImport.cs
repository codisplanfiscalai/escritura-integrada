using Microsoft.Data.Sqlite;

namespace Escriture.Monitor;

public sealed record Imported(int Pending, int Receipts, int Held, int Sources, int Port)
{
    public override string ToString() => $"{Pending} pendente(s), {Receipts} recibo(s), {Sources} origem(ns) importada(s). " +
        $"{Held} item(ns) bloqueado(s) continuam na fila original. Porta de origem: {Port}.";
}

public sealed partial class Queue
{
    // A snapshot of the old queue is read without opening its token or altering the old database.
    public Imported ImportSync(string path, Profile profile, CancellationToken ct)
    {
        using var source = new SqliteConnection(new SqliteConnectionStringBuilder {
            DataSource = path, Mode = SqliteOpenMode.ReadOnly, Pooling = false
        }.ToString());
        source.Open();
        using var snapshot = source.BeginTransaction(deferred: true);
        using var read = source.CreateCommand();
        read.Transaction = snapshot;
        read.CommandText = "SELECT b.url,b.company,b.est,o.installation,o.port FROM binding b JOIN sync_options o ON b.id=o.id WHERE b.id=1";
        int port;
        using (var row = read.ExecuteReader())
        {
            if (!row.Read() || Gateway.ParseOrigin(row.GetString(0)) != Gateway.ParseOrigin(profile.Origin) ||
                row.GetInt32(1) != profile.Binding.Company || row.GetString(2) != profile.Binding.TaxId ||
                row.GetString(3) != profile.Binding.Installation)
                throw new InvalidDataException("A origem, empresa, estabelecimento e instalação devem corresponder ao vínculo do Monitor.");
            port = row.GetInt32(4);
        }
        using var tx = db.BeginTransaction();
        int pending = 0, receipts = 0, held = 0, sources = 0;
        read.CommandText = """
            SELECT q.sha,q.name,CASE WHEN q.receipt IS NULL AND length(q.raw)<=8388608 THEN q.raw END,
                   q.receipt,p.state,h.sha FROM queue q
            LEFT JOIN processing p ON p.sha=q.sha LEFT JOIN file_holds h ON h.sha=q.sha ORDER BY q.rowid
            """;
        using (var row = read.ExecuteReader())
        {
            while (row.Read())
            {
                ct.ThrowIfCancellationRequested();
                if (!row.IsDBNull(5) && row.IsDBNull(3)) { held++; continue; }
                var hash = row.GetString(0);
                var name = row.GetString(1);
                if (hash.Length != 64 || !hash.All(Uri.IsHexDigit) || name.Length is 0 or > 240 || name.Any(c => c < 32 || c is '/' or '\\'))
                    throw new InvalidDataException("A fila do Sync contém uma identificação de arquivo inválida.");
                if (row.IsDBNull(3))
                {
                    if (row.IsDBNull(2) || (byte[])row[2] is not { Length: >0 } bytes || Content.Hash(bytes) != hash)
                        throw new InvalidDataException("Os bytes pendentes não correspondem ao SHA-256 da fila antiga.");
                    pending += Run("INSERT OR IGNORE INTO files(hash,filename,data) VALUES($p0,$p1,$p2)", hash, name, bytes);
                    continue;
                }
                var protocol = row.GetString(3);
                if (protocol.Length != 32 || !protocol.All(Uri.IsHexDigit)) throw new InvalidDataException("Recibo antigo inválido.");
                var state = (row.IsDBNull(4) ? "" : row.GetString(4)) switch {
                    "disponivel" or "evento" or "concluido" => "concluido", "parcial" => "parcial", "revisao" => "revisao", _ => "enviado"
                };
                receipts += Run("""
                    INSERT INTO files(hash,filename,protocol,state) VALUES($p0,$p1,$p2,$p3)
                    ON CONFLICT(hash) DO UPDATE SET protocol=excluded.protocol,state=excluded.state,
                    due=0,detail='',data=CASE WHEN excluded.state='concluido' THEN NULL ELSE files.data END
                    WHERE files.protocol=''
                    """, hash, name, protocol, state);
            }
        }
        read.CommandText = """
            SELECT s.id,s.name,s.channel,s.digest,(s.active AND CASE WHEN s.channel='webhook' THEN o.webhook ELSE o.api END)
            FROM local_sources s,sync_options o WHERE o.id=1 AND s.channel IN ('api','webhook','websocket')
            """;
        var sourceIds = new Dictionary<long, string>();
        using (var row = read.ExecuteReader()) while (row.Read())
        {
            ct.ThrowIfCancellationRequested();
            string digest = row.GetString(3), channel = row.GetString(2);
            if (digest.Length != 64 || !digest.All(Uri.IsHexDigit)) throw new InvalidDataException("Origem da fila antiga inválida.");
            string id = Guid.NewGuid().ToString("N");
            sources += Run("INSERT OR IGNORE INTO local_sources(id,name,channel,digest,active) VALUES($p0,$p1,$p2,$p3,$p4)",
                id, row.GetString(1), channel, digest, row.GetInt32(4));
            using var actual = Command("SELECT id FROM local_sources WHERE digest=$p0 AND channel=$p1", digest, channel);
            sourceIds[row.GetInt64(0)] = actual.ExecuteScalar() as string ?? throw new InvalidDataException("Canal divergente para a origem importada.");
        }
        read.CommandText = """
            SELECT s.id,c.sha FROM captures c JOIN local_sources s ON c.source=(s.channel || ':' || s.id)
            """;
        using (var row = read.ExecuteReader()) while (row.Read())
        {
            ct.ThrowIfCancellationRequested();
            if (sourceIds.TryGetValue(row.GetInt64(0), out string? id))
                Run("INSERT OR IGNORE INTO local_captures(source,hash) SELECT $p0,$p1 WHERE EXISTS(SELECT 1 FROM files WHERE hash=$p1)",
                    id, row.GetString(1));
        }
        tx.Commit();
        return new(pending, receipts, held, sources, port);
    }
}
