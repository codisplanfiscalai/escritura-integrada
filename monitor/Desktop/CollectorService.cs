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
    protected override void OnStart(string[] args) => worker = Task.Run(() => Run(stopping.Token));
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
        history.Insert(0, DateTime.Now.ToString("dd/MM HH:mm:ss") + "  " + message);
        if (history.Count > 250) history.RemoveAt(250);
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
                try
                {
                    File.WriteAllBytes(SnapshotFile+".tmp",JsonSerializer.SerializeToUtf8Bytes(new ServiceSnapshot(state,files,history)));
                    File.Move(SnapshotFile+".tmp",SnapshotFile,true);
                }
                catch (IOException) { }
                using var timer = CancellationTokenSource.CreateLinkedTokenSource(ct);
                timer.CancelAfter(TimeSpan.FromSeconds(30));
                try { await changes.Reader.ReadAsync(timer.Token); }
                catch (OperationCanceledException) when (!ct.IsCancellationRequested) { }
                await Task.Delay(3000,ct);
            }
        }
        catch (OperationCanceledException) when (ct.IsCancellationRequested) { }
        finally { foreach (var watcher in watchers) watcher.Dispose(); }
    }
}
