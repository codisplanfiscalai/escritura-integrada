using System.IO;
using System.Windows.Threading;

namespace Escriture.Monitor.Desktop;

internal static class NfceTrayCollector
{
    internal static async Task Run(Dispatcher dispatcher, Action<string,string> status, CancellationToken ct)
    {
        var workers = new Dictionary<(string, string), NfceKeyWorker>();
        try
        {
            while (!ct.IsCancellationRequested)
            {
                try
                {
                    if (!File.Exists(CollectorService.PauseFile))
                    {
                        List<Saved> profiles;
                        using (await Settings.Lock(ct)) profiles = Settings.Load();
                        var stations = profiles.Where(s => s.Profile.Uf == "29").ToArray();
                        var active = stations.Select(s => (s.Key,s.Profile.Certificate)).ToHashSet();
                        foreach (var key in workers.Keys.Where(k => !active.Contains(k)).ToArray()) workers.Remove(key);
                        var ticks = new List<Task>();
                        foreach (var station in stations)
                        {
                            var key = (station.Key,station.Profile.Certificate);
                            if (!workers.TryGetValue(key, out var worker))
                                workers[key] = worker = new(Settings.Home, Settings.Certificate, new NfceBrowserSession(dispatcher,station.Key));
                            ticks.Add(Tick(station,worker));
                        }
                        await Task.WhenAll(ticks);
                    }
                }
                catch (Exception e) when (!ct.IsCancellationRequested && e is IOException or UnauthorizedAccessException) { }
                await Task.Delay(TimeSpan.FromSeconds(10),ct);
            }
        }
        catch (OperationCanceledException) when (ct.IsCancellationRequested) { }

        async Task Tick(Saved station,NfceKeyWorker worker)
        {
            try
            {
                string? info = await worker.Tick(new(station.Profile,station.QueueFile,station.Token),ct);
                if (info!=null && !ct.IsCancellationRequested) status(station.Key,info);
            }
            catch (Exception ex) when (!ct.IsCancellationRequested)
            {
                status(station.Key, ex is Backoff ? "Aguardando o intervalo solicitado pelo Escriture." : "Falha na comunicação ou leitura da configuração da coleta.");
            }
        }
    }
}
