using System.IO;
using System.ServiceProcess;
using System.Text.Json;
using System.Threading.Channels;

namespace Escriture.Monitor.Desktop;

public sealed record ServiceSnapshot(string State, List<string> Files, List<string> Activity);

public sealed class CollectorService : ServiceBase
{
    public const string NameInWindows = "EscritureMonitor";
    public static string SnapshotFile => Path.Combine(Settings.Home,"atividade.json");
    public static string PauseFile => Path.Combine(Settings.Home,"pausado");
    readonly CancellationTokenSource stopping = new();
    readonly Channel<bool> changes = Channel.CreateBounded<bool>(1);
    readonly List<FileSystemWatcher> watchers = [];
    readonly List<string> history = [];
    Task? worker;
    string[] watched = [];
    public CollectorService() { ServiceName = NameInWindows; CanShutdown = true; AutoLog = false; }
    protected override void OnStart(string[] args) => worker = Task.WhenAll(Task.Run(() => Run(stopping.Token)), Task.Run(() => RunNfce(stopping.Token)));
    protected override void OnShutdown() => StopWorker();
    protected override void OnStop()
    {
        RequestAdditionalTime(30000);
        StopWorker();
    }
    void StopWorker()
    {
        stopping.Cancel();
        worker?.GetAwaiter().GetResult();
    }
    void Log(string message)
    {
        lock(history)
        {
            history.Insert(0, DateTime.Now.ToString("dd/MM HH:mm:ss") + "  " + message);
            if (history.Count > 250) history.RemoveAt(250);
        }
    }
    List<string> HistorySnapshot() { lock(history) return [..history]; }
    async Task RunNfce(CancellationToken ct)
    {
        var runners=new Dictionary<string,NfceKeyWorker>();
        var previous=new Dictionary<string,string?>();
        while(!ct.IsCancellationRequested)
        {
            try
            {
                if(!File.Exists(PauseFile))
                {
                    List<Saved> profiles;
                    using(await Settings.Lock(ct)) profiles=Settings.Load();
                    foreach(var profile in profiles)
                    {
                        if(!runners.TryGetValue(profile.Key,out var collector)) runners[profile.Key]=collector=new(Settings.Home,Settings.Certificate);
                        try
                        {
                            var info=await collector.Tick(new(profile.Profile,profile.QueueFile,profile.Token),ct,deliveryOnly:true);
                            if(info!=null && previous.GetValueOrDefault(profile.Key)!=info) Log("NFC-e BA • "+info);
                            previous[profile.Key]=info;
                        }
                        catch(Exception ex) when(!ct.IsCancellationRequested)
                        {
                            string info=ex is Backoff ? "Aguardando intervalo do Escriture." : "Falha na comunicação ou na guarda local.";
                            if(previous.GetValueOrDefault(profile.Key)!=info) Log("NFC-e BA • "+info);
                            previous[profile.Key]=info;
                        }
                    }
                }
            }
            catch(OperationCanceledException) when(ct.IsCancellationRequested) { break; }
            catch(Exception) when(!ct.IsCancellationRequested) { Log("NFC-e BA • Perfis temporariamente indisponíveis."); }
            try { await Task.Delay(TimeSpan.FromSeconds(30),ct); } catch(OperationCanceledException) when(ct.IsCancellationRequested) { break; }
        }
    }
    void Watch(List<Saved> profiles)
    {
        var paths = profiles.SelectMany(p => p.Profile.Folders).Append(Settings.Home)
            .Distinct(StringComparer.OrdinalIgnoreCase).Order().ToArray();
        if (watched.SequenceEqual(paths) && watchers.Count == paths.Length) return;
        foreach (var watcher in watchers) watcher.Dispose();
        watchers.Clear();
        watched = paths;
        foreach (var path in paths)
        {
            try
            {
                var watcher = new FileSystemWatcher(path) { IncludeSubdirectories = path != Settings.Home };
                void Changed(object sender,FileSystemEventArgs e)
                {
                    if (path != Settings.Home || e.Name is "pausado" or "empresas.json") changes.Writer.TryWrite(true);
                }
                watcher.Created += Changed; watcher.Changed += Changed; watcher.Renamed += Changed; watcher.Deleted += Changed;
                watcher.Error += (_,_) => changes.Writer.TryWrite(true);
                watchers.Add(watcher); watcher.EnableRaisingEvents = true;
            }
            catch (Exception e) { Log(path + " — " + e.Message); }
        }
    }
    static async Task PublishActivity(ServiceSnapshot snapshot, Task nextCycle, CancellationToken ct)
    {
        string pendingFile = SnapshotFile + ".tmp";
        byte[]? content = JsonSerializer.SerializeToUtf8Bytes(snapshot);
        int delayMs = 100;
        while (true)
        {
            try
            {
                if (content != null)
                {
                    File.WriteAllBytes(pendingFile, content);
                    content = null;
                }
                File.Move(pendingFile, SnapshotFile, true);
                return;
            }
            catch (Exception ex) when (
                (ex is IOException && (ex.HResult & 0xffff) is 32 or 33) ||
                (content is null && ex is UnauthorizedAccessException && (ex.HResult & 0xffff) == 5))
            {
                // Windows also returns ERROR_ACCESS_DENIED when replacing a destination
                // opened without FILE_SHARE_DELETE. Surface a persistent failure at the next cycle.
                if (nextCycle.IsCompleted || ct.IsCancellationRequested) throw;
                await Task.WhenAny(nextCycle, Task.Delay(delayMs, ct));
                delayMs = Math.Min(1000, delayMs * 2);
            }
        }
    }

    async Task Run(CancellationToken ct)
    {
        var runner = new Collector(Settings.Certificate);
        await using var receiver = new LocalReceiver(Log);
        List<string> files = [];
        try
        {
            while (!ct.IsCancellationRequested)
            {
                string state = "Coleta ativa";
                try
                {
                    List<Saved> profiles;
                    using (await Settings.Lock(ct))
                    {
                        if (!Settings.Dedicated) Settings.ImportPrevious();
                        Settings.ImportEnrollment();
                        profiles = Settings.Load();
                    }
                    var installations = profiles.Select(row => new Installation(row.Profile, row.QueueFile, row.Token)).ToArray();
                    await receiver.Configure(installations.Select(row => row.QueueFile), LocalReceiver.Port(Settings.Home), ct);
                    Watch(profiles);
                    if (File.Exists(PauseFile)) state = "Coleta pausada";
                    else files = await runner.Cycle(installations,Log,ct);
                }
                catch (Exception ex) when (!ct.IsCancellationRequested) { state = "Falha na coleta"; Log(ex.Message); }
                using var timer = CancellationTokenSource.CreateLinkedTokenSource(ct);
                timer.CancelAfter(TimeSpan.FromSeconds(30));
                var nextCycle = changes.Reader.ReadAsync(timer.Token).AsTask();
                try { await PublishActivity(new ServiceSnapshot(state, files, HistorySnapshot()), nextCycle, timer.Token); }
                catch (Exception ex) when (ex is IOException or UnauthorizedAccessException)
                {
                    Log("Falha ao atualizar o arquivo de atividade: " + ex.Message);
                }
                try { await nextCycle; }
                catch (OperationCanceledException) when (!ct.IsCancellationRequested) { }
                await Task.Delay(3000,ct);
            }
        }
        catch (OperationCanceledException) when (ct.IsCancellationRequested) { }
        finally { foreach (var watcher in watchers) watcher.Dispose(); }
    }
}
