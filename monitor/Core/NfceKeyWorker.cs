using System.Net;
using System.Net.Http.Json;
using System.Security.Cryptography.X509Certificates;
using System.Text.Json;
using Microsoft.Data.Sqlite;

namespace Escriture.Monitor;

// Implement a transport only after its complete, authenticated exchange has been reproduced.
public interface INfcePortal
{
    string Engine { get; }
    Task<byte[]> Obtain(NfceReservation task, X509Certificate2 certificate, CancellationToken ct);
}
public sealed class NfcePortalFailure(string code, long retryAfter = 0) : Exception(code)
{
    public string Code { get; } = code;
    public long RetryAfter { get; } = retryAfter;
}
public sealed partial class Gateway
{
    public Task<JsonElement> NfcePost(string path,object payload,CancellationToken ct) =>
        Request(new(HttpMethod.Post,path){Content=JsonContent.Create(payload)},ct);
}
public sealed class NfceStationSlot
{
    readonly string connection;
    public NfceStationSlot(string protectedDirectory)
    {
        connection=new SqliteConnectionStringBuilder {DataSource=Path.Combine(protectedDirectory,"nfce-ba-portal.sqlite3")}.ToString();
        Execute("CREATE TABLE IF NOT EXISTS slot(id INTEGER PRIMARY KEY,owner TEXT,expires INTEGER NOT NULL,due INTEGER NOT NULL)");
    }
    int Execute(string sql,params object[] values)
    {
        using var db=new SqliteConnection(connection);
        db.Open();
        using var cmd=db.CreateCommand();
        cmd.CommandText=sql;
        for(int i=0;i<values.Length;i++) cmd.Parameters.AddWithValue("$p"+i,values[i]);
        return cmd.ExecuteNonQuery();
    }
    public bool Take(string owner) => Execute("""
        INSERT INTO slot VALUES(1,$p0,$p1,0) ON CONFLICT(id) DO UPDATE SET owner=excluded.owner,expires=excluded.expires
        WHERE slot.expires<=$p2 AND slot.due<=$p2
        """,owner,Queue.Now+180,Queue.Now)==1;
    public bool Renew(string owner) => Execute("UPDATE slot SET expires=$p0 WHERE id=1 AND owner=$p1 AND expires>$p2",Queue.Now+180,owner,Queue.Now)==1;
    public void Release(string owner,long delay) => Execute("UPDATE slot SET owner=NULL,expires=0,due=MAX(due,$p0) WHERE id=1 AND owner=$p1",Queue.Now+delay,owner);
}

public sealed class NfceKeyWorker(string protectedDirectory, Func<string,X509Certificate2> certificate, INfcePortal? portal=null)
{
    readonly string instance=Guid.NewGuid().ToString("N");
    static object Proof(NfceReservation t) => new {generation=t.Generation,token=t.Token};
    static string TaskPath(NfceReservation t,string op) => "nfce-tasks/"+t.Id+"/"+op;
    static long Free(string path) => new DriveInfo(Path.GetPathRoot(Path.GetFullPath(path))!).AvailableFreeSpace;

    public async Task<string?> Tick(Installation install,CancellationToken ct)
    {
        var p=install.Profile;
        using var api=new Gateway(p.Origin,install.Token());
        if(await api.Identify(ct)!=p.Binding) throw new InvalidDataException("A instalação do Monitor mudou.");
        using var queue=new Queue(install.QueueFile);
        var local=queue.PendingNfce(p);
        if(api.Policy?.Nfce==null && local==null) return null; // existing/older servers
        if(local?.Protocol!=null)
        {
            var row=await api.NfcePost(TaskPath(local.Task,"report"),new {lease=Proof(local.Task),worker_instance_id=local.Task.Worker,
                state="receipt_observed",protocol=local.Protocol,xml_sha256=local.Hash},ct);
            var result=row.GetProperty("task");
            queue.NfceResolved(local,result.GetProperty("state").GetString()!,result.GetProperty("xml_sha256").GetString(),
                               result.GetProperty("protocol").GetString());
            queue.NfceDelay(local.Task.Id,30);
            return "Recibo de NFC-e consultado.";
        }
        if(local?.Hash!=null)
        {
            // Includes recovery of a 202 lost in transit, even after the acquisition was disabled.
            try
            {
                var receipt=await api.SendNfce(queue.NfceItem(local),p.Binding,local.Task,ct);
                queue.NfceSent(local,receipt);
                return "Original entregue, aguardando confirmação no acervo.";
            }
            catch(HttpRequestException ex) when(ex.StatusCode==HttpStatusCode.Conflict) { }
        }
        if(api.Policy?.Nfce?.Enabled!=true || api.Policy.Mode!="local" || api.StateCode!="29") return null;
        string certState;
        try { using var cert=certificate(p.Certificate); certState=CheckCertificate(cert); }
        catch (Exception ex) when(ex is System.Security.Cryptography.CryptographicException or InvalidDataException or UnauthorizedAccessException)
        { certState="private_key_unavailable"; }
        string[] caps=portal==null ? ["nfce_ba_svrs_v1"] : ["nfce_ba_svrs_v1","svrs_"+portal.Engine+"_v1"];
        var announced=await api.NfcePost("capabilities",new {protocol_version=1,monitor_version=System.Reflection.Assembly.GetEntryAssembly()?.GetName().Version?.ToString() ?? "unknown",
            platform=OperatingSystem.IsWindows()?"windows":OperatingSystem.IsMacOS()?"macos":"linux",worker_instance_id=instance,capabilities=caps,
            health=new {certificate=certState,interactive_session=Environment.UserInteractive,webview2_runtime="not_required",
                pending_bytes=queue.NfcePendingBytes(),free_disk_bytes=Free(install.QueueFile)}},ct);
        var reason=announced.GetProperty("nfce_ba_svrs").GetProperty("reason").GetString();
        if(portal==null || (reason!=null && local?.Hash==null)) return reason;
        var station=new NfceStationSlot(protectedDirectory);
        if(!station.Take(instance)) return null;
        long delay=5;
        try
        {
            var request=new Dictionary<string,object> {["protocol_version"]=1,["worker_instance_id"]=instance};
            if(local!=null) request["resume_task_id"]=local.Task.Id;
            var response=await api.NfcePost("nfce-tasks/claim",request,ct);
            if(response.GetProperty("task").ValueKind==JsonValueKind.Null)
            {
                if(local!=null && response.GetProperty("resolved_task") is {ValueKind:JsonValueKind.Object} resolved)
                    queue.NfceResolved(local,resolved.GetProperty("state").GetString()!,resolved.GetProperty("xml_sha256").GetString(),
                        resolved.GetProperty("protocol").GetString());
                return null;
            }
            var grant=response.GetProperty("task");
            var task=grant.GetProperty("task");var lease=grant.GetProperty("lease");var rules=grant.GetProperty("policy");
            if(task.GetProperty("company_id").GetInt32()!=p.Binding.Company || task.GetProperty("establishment").GetString()!=p.Binding.TaxId ||
               task.GetProperty("effective_installation_id").GetString()!=p.Binding.Installation || task.GetProperty("environment").GetString()!="production" ||
               task.GetProperty("provider").GetString()!="nfce_ba_svrs" || rules.GetProperty("engine").GetString()!=portal.Engine)
                throw new InvalidDataException("Contexto da reserva divergente.");
            var t=new NfceReservation(task.GetProperty("id").GetString()!,task.GetProperty("access_key").GetString()!,task.GetProperty("period").GetString()!,
                lease.GetProperty("generation").GetInt64(),lease.GetProperty("token").GetString()!,instance);
            queue.ReserveNfce(p,t);
            delay=rules.GetProperty("min_interval_seconds").GetInt64();
            if(local?.Hash!=null) return "Entrega local reservada novamente.";
            using var stop=CancellationTokenSource.CreateLinkedTokenSource(ct);
            var renew=Heartbeat(api,station,t,stop);
            try
            {
                await api.NfcePost(TaskPath(t,"report"),new {lease=Proof(t),worker_instance_id=instance,state="downloading"},stop.Token);
                var budget=rules.GetProperty("max_pending_bytes").GetInt64();
                if(queue.NfcePendingBytes()>=budget || Free(install.QueueFile)<2L*Content.Limit)
                    throw new NfcePortalFailure("nfce_local_storage_full");
                using var cert=certificate(p.Certificate);
                var bytes=await portal.Obtain(t,cert,stop.Token);
                stop.Token.ThrowIfCancellationRequested();
                try { queue.PersistDownloaded(p,t,bytes,budget,Free(install.QueueFile)); }
                catch(IOException) { throw new NfcePortalFailure("nfce_local_storage_full"); }
                await api.NfcePost(TaskPath(t,"report"),new {lease=Proof(t),worker_instance_id=instance,state="downloaded",xml_sha256=Content.Hash(bytes),byte_count=bytes.Length,engine=portal.Engine},stop.Token);
                return "Original preservado no computador para entrega.";
            }
            catch(Exception ex) when(ex is NfcePortalFailure or InvalidDataException or System.Xml.XmlException or TimeoutException)
            {
                var failure=ex as NfcePortalFailure;
                string code=failure?.Code ?? (ex is TimeoutException?"nfce_portal_unavailable":"nfce_invalid_original");
                delay=Math.Max(delay,failure?.RetryAfter??0);
                await api.NfcePost(TaskPath(t,"report"),new {lease=Proof(t),worker_instance_id=instance,state="failed",
                    failure=new {code,detail="Consulta interrompida na estação.",retry_after_seconds=delay}},ct);
                queue.NfceDeferred(t.Id);
                return "Consulta interrompida. Consulte o motivo no lote.";
            }
            finally
            {
                await stop.CancelAsync();
                try { await renew; } catch(OperationCanceledException) when(stop.IsCancellationRequested) { }
            }
        }
        finally {station.Release(instance,delay);}
    }

    async Task Heartbeat(Gateway api,NfceStationSlot slot,NfceReservation t,CancellationTokenSource stop)
    {
        try
        {
            using var timer=new PeriodicTimer(TimeSpan.FromSeconds(30));
            while(await timer.WaitForNextTickAsync(stop.Token))
            {
                if(!slot.Renew(instance)) break;
                var ack=await api.NfcePost(TaskPath(t,"renew"),new {lease=Proof(t),worker_instance_id=instance,phase="downloading"},stop.Token);
                if(ack.GetProperty("cancel_requested").GetBoolean()) break;
            }
        }
        finally { await stop.CancelAsync(); }
    }

    public static string CheckCertificate(X509Certificate2 cert)
    {
        if(DateTime.Now<cert.NotBefore || DateTime.Now>cert.NotAfter) return "expired";
        if(!cert.HasPrivateKey) return "private_key_unavailable";
        using var key=cert.GetRSAPrivateKey();
        if(key==null) return "private_key_unavailable";
        // Prove access to the private key with a random, non-fiscal challenge.
        byte[] challenge=System.Security.Cryptography.RandomNumberGenerator.GetBytes(32);
        key.SignData(challenge,System.Security.Cryptography.HashAlgorithmName.SHA256,System.Security.Cryptography.RSASignaturePadding.Pkcs1);
        return "ready";
    }
}
