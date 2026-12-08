using Microsoft.Data.Sqlite;
namespace Escriture.Monitor;

public sealed partial class Queue : IDisposable
{
    readonly SqliteConnection db;
    public Queue(string file) : this(file, true) { }

    internal Queue(string file, bool initialize)
    {
        db = new(new SqliteConnectionStringBuilder { DataSource = file, Mode = initialize ? SqliteOpenMode.ReadWriteCreate : SqliteOpenMode.ReadWrite }.ToString());
        db.Open();
        if (!initialize) return;
        Run("""
        PRAGMA journal_mode=WAL;
        PRAGMA foreign_keys=ON;
        CREATE TABLE IF NOT EXISTS files(hash TEXT PRIMARY KEY, filename TEXT NOT NULL, data BLOB,
          protocol TEXT NOT NULL DEFAULT '', state TEXT NOT NULL DEFAULT 'pendente', due INTEGER DEFAULT 0, detail TEXT DEFAULT '');
        CREATE TABLE IF NOT EXISTS local_sources(id TEXT PRIMARY KEY, name TEXT NOT NULL, channel TEXT NOT NULL, digest TEXT UNIQUE NOT NULL, active INTEGER NOT NULL DEFAULT 1);
        CREATE TABLE IF NOT EXISTS local_captures(source TEXT NOT NULL, hash TEXT NOT NULL, PRIMARY KEY(source,hash));
        CREATE TABLE IF NOT EXISTS nfce_key_deliveries(task TEXT PRIMARY KEY, company INTEGER NOT NULL, establishment TEXT NOT NULL,
          installation TEXT NOT NULL, origin TEXT NOT NULL, certificate TEXT NOT NULL, access_key TEXT NOT NULL, period TEXT NOT NULL,
          generation INTEGER NOT NULL, lease TEXT NOT NULL, worker TEXT NOT NULL, hash TEXT REFERENCES files(hash), protocol TEXT,
          state TEXT NOT NULL, due INTEGER NOT NULL DEFAULT 0);
        CREATE INDEX IF NOT EXISTS nfce_local_hash ON nfce_key_deliveries(hash,state);
        CREATE TABLE IF NOT EXISTS remote_pause(id INTEGER PRIMARY KEY CHECK(id=1),until INTEGER NOT NULL);
        CREATE INDEX IF NOT EXISTS files_due ON files(due) WHERE state IN ('pendente','enviado');
        CREATE TABLE IF NOT EXISTS science(access_key TEXT PRIMARY KEY, expires INTEGER, state TEXT, signed_xml TEXT, lot TEXT);
        CREATE TABLE IF NOT EXISTS fiscal(service TEXT PRIMARY KEY, cursor INTEGER NOT NULL, due INTEGER NOT NULL);
        """);
    }
    SqliteCommand Command(string sql, params object[] values)
    {
        var cmd = db.CreateCommand();
        cmd.CommandText = sql;
        for (int i = 0; i < values.Length; i++) cmd.Parameters.AddWithValue("$p" + i, values[i]);
        return cmd;
    }
    int Run(string sql, params object[] values)
    {
        using var cmd = Command(sql, values);
        return cmd.ExecuteNonQuery();
    }
    public void Add(Document doc)
    {
        if (doc.Data.Length is 0 or > Content.Limit) throw new InvalidDataException("Arquivo vazio ou superior a 8 MiB.");
        StoreStandard(Content.Hash(doc.Data), doc.Name, doc.Data);
    }
    public (long cursor, long due) Position(string service)
    {
        using var cmd = Command("SELECT cursor,due FROM fiscal WHERE service=$p0", service);
        using var row = cmd.ExecuteReader();
        return row.Read() ? (row.GetInt64(0), row.GetInt64(1)) : (0, 0);
    }
    public void SavePage(string service, Page page, string? target = null, bool science = false)
    {
        using var tx = db.BeginTransaction();
        foreach (var doc in page.Documents)
        {
            Add(doc);
            if (service != "NF-e" || target == null) continue;
            using var stream = new MemoryStream(doc.Data);
            var root = System.Xml.Linq.XElement.Load(stream);
            if (science && Science.Target(root, target) is ScienceTarget next)
                Run("INSERT OR IGNORE INTO science(access_key,expires,state) VALUES($p0,$p1,'pendente')", next.Key, next.Until);
            if (Science.Supersedes(root) is string key)
                Run("INSERT INTO science(access_key,state) VALUES($p0,'dispensada') ON CONFLICT(access_key) DO UPDATE SET state='dispensada' WHERE state='pendente'",key);
        }
        Run("INSERT OR REPLACE INTO fiscal VALUES($p0,$p1,$p2)", service, page.Cursor, Now + (long)page.Delay.TotalSeconds);
        tx.Commit();
    }
    public string? NextScience()
    {
        Run("UPDATE science SET state='prazo encerrado' WHERE state='pendente' AND expires<$p0", Now);
        using var cmd = Command("SELECT access_key FROM science WHERE state='pendente' ORDER BY expires LIMIT 1");
        return cmd.ExecuteScalar() as string;
    }
    public void MarkSending(Prepared prepared) => Run("UPDATE science SET state='aguardando conciliação',signed_xml=$p0,lot=$p1 WHERE access_key=$p2",
        prepared.Event.ToString(System.Xml.Linq.SaveOptions.DisableFormatting), prepared.Lot, prepared.Key);
    public void FinishScience(string key, string state, Document? receipt)
    {
        using var tx = db.BeginTransaction();
        if (receipt != null) Add(receipt);
        Run("UPDATE science SET state=$p0 WHERE access_key=$p1", state,key);
        tx.Commit();
    }
    public static long Now => DateTimeOffset.UtcNow.ToUnixTimeSeconds();
    public long ResumeAfter()
    {
        using var cmd = Command("SELECT until FROM remote_pause WHERE id=1");
        return cmd.ExecuteScalar() is long until ? until : 0;
    }
    public void PauseRemote(DateTimeOffset until) => Run("""
        INSERT INTO remote_pause(id,until) VALUES(1,$p0)
        ON CONFLICT(id) DO UPDATE SET until=MAX(until,excluded.until)
        """, Math.Max(Now + 1, until.ToUnixTimeSeconds()));
    public Item? Next()
    {
        using var cmd = Command("SELECT hash,filename,CASE WHEN protocol='' THEN data END,protocol FROM files WHERE state IN ('pendente','enviado') AND due <= $p0 ORDER BY due,rowid LIMIT 1", Now);
        using var row = cmd.ExecuteReader();
        return row.Read() ? new(row.GetString(0), row.GetString(1), row.IsDBNull(2) ? [] : (byte[])row[2], row.GetString(3)) : null;
    }
    public void Sent(Item item, string protocol) => Run("UPDATE files SET protocol=$p0,state='enviado',due=$p2,detail='' WHERE hash=$p1", protocol, item.Hash, Now + 2);
    public void Checked(Item item, string state)
    {
        using var tx = db.BeginTransaction();
        Run("UPDATE files SET state=$p0,due=$p1,detail='' WHERE hash=$p2", state, Now + 60, item.Hash);
        TryReleaseBlob(item.Hash);
        tx.Commit();
    }
    public void Retry(Item item, string detail) => Run("UPDATE files SET due=$p0,detail=$p1 WHERE hash=$p2", Now+300, detail, item.Hash);
    public List<string> Recent()
    {
        using var cmd = Command("SELECT filename,state,protocol,detail FROM files ORDER BY rowid DESC LIMIT 100");
        using var row = cmd.ExecuteReader();
        List<string> results = [];
        while (row.Read()) results.Add($"{row[1]}  {row[0]}  {row[2]} {row[3]}");
        row.Close();
        using var events = Command("SELECT access_key,state FROM science ORDER BY rowid DESC LIMIT 100");
        using var rows = events.ExecuteReader();
        while (rows.Read()) results.Add($"Ciência {rows[1]}  {rows[0]}");
        rows.Close();
        using var deliveries = Command("SELECT access_key,state FROM nfce_key_deliveries ORDER BY rowid DESC LIMIT 100");
        using var local = deliveries.ExecuteReader();
        while (local.Read()) results.Add($"NFC-e BA {local[1]}  {local[0]}");
        return results;
    }
    public void Dispose() => db.Dispose();
}
