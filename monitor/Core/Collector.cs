using System.Net.Http;
using System.Security.Cryptography.X509Certificates;
namespace Escriture.Monitor;

public sealed record Installation(Profile Profile, string QueueFile, Func<string> Token);

public sealed class Collector(Func<string, X509Certificate2> openCertificate)
{
    readonly Dictionary<string,Folders> folders = [];
    readonly HashSet<string> pendingFolders = [];
    readonly Dictionary<string,DateTimeOffset> resume = [];
    public async Task<List<string>> Cycle(IEnumerable<Installation> profiles, Action<string> report, CancellationToken ct)
    {
        List<string> recent = [];
        foreach (var config in profiles)
        {
            var p = config.Profile;
            string prefix = p.Binding.TaxId + " • ";
            try
            {
                using var queue = new Queue(config.QueueFile);
                if (!folders.TryGetValue(config.QueueFile, out var scan)) folders[config.QueueFile] = scan = new();
                await scan.Scan(p, queue, message => report(prefix + message), ct);
                try
                {
                    if (resume.TryGetValue(config.QueueFile, out var until) && until > DateTimeOffset.UtcNow) continue;
                    using var api = new Gateway(p.Origin, config.Token());
                    if (await api.Identify(ct) != p.Binding) throw new InvalidDataException("Token vinculado a outra instalação.");
                    for (int i = 0; i < 100 && queue.Next() is Item item; i++)
                    {
                        try
                        {
                            if (item.Protocol == "") queue.Sent(item, await api.Send(item, p.Binding, ct));
                            else queue.Checked(item, await api.Receipt(item, p.Binding, ct));
                        }
                        catch (Exception ex) when (ex is not OperationCanceledException || !ct.IsCancellationRequested)
                        {
                            if (ex is Backoff retry) resume[config.QueueFile] = retry.Until;
                            queue.Retry(item, ex.Message);
                            report(prefix + item.Name + " — " + ex.Message);
                            if (ex is HttpRequestException) break;
                        }
                    }
                    if (resume.GetValueOrDefault(config.QueueFile) > DateTimeOffset.UtcNow) continue;
                    if (api.Policy?.Folders is string[] requested && !requested.SequenceEqual(p.Folders, Folders.PathComparer))
                    {
                        if (pendingFolders.Add(config.QueueFile)) report(prefix + "Há pastas indicadas pelo portal. Abra o painel e valide o vínculo para revisá-las.");
                    }
                    else pendingFolders.Remove(config.QueueFile);
                    try { await api.ReportFolders(p.Folders, ct); }
                    catch (HttpRequestException ex) { report(prefix + "Falha ao informar as pastas ao portal: " + ex.Message); }
                    if (api.Policy != null) p = api.Policy.Apply(p);
                    else p = p with { Uf = api.StateCode, Services = p.Services.Where(s =>
                        (api.StateCode.Length > 0 || s == "NFS-e") && (!s.StartsWith("RS ") || api.StateCode == "43")
                        && (!s.StartsWith("SC ") || api.StateCode == "42")).ToArray() };
                    if (p.Local && p.Services.Length > 0)
                        await Collect(p, queue, api, message => report(prefix + message), ct);
                    else if (!p.Local)
                    {
                        var policies = await api.FiscalStatus(p.Binding, ct);
                        report(prefix + "Automação no servidor • " + string.Join(", ", policies.EnumerateObject()
                            .Select(v => v.Name + (v.Value.GetProperty("enabled").GetBoolean() ? " habilitada" : " desabilitada"))));
                    }

                }
                finally { recent.AddRange(queue.Recent().Select(row => prefix + row)); }
            }
            catch (Backoff ex) { resume[config.QueueFile] = ex.Until; report(prefix + ex.Message); }
            catch (Exception ex) when (ex is not OperationCanceledException || !ct.IsCancellationRequested) { report(prefix + ex.Message); }
        }
        return recent;
    }
    async Task Collect(Profile p, Queue queue, Gateway api, Action<string> report, CancellationToken ct)
    {
        var due = p.Services.Where(s => queue.Position(s).due <= Queue.Now).ToArray();
        bool maySign = p.AutoScience && p.Services.Contains("NF-e");
        if (due.Length == 0 && (!maySign || queue.NextScience() == null)) return;
        var policy = await api.FiscalStatus(p.Binding, ct);
        using var cert = openCertificate(p.Certificate);
        using var client = Distribution.Open(cert);
        foreach (string service in due)
        {
            if (policy.TryGetProperty(service, out var status) &&
                (status.GetProperty("enabled").GetBoolean() || status.GetProperty("next_allowed_at").GetInt64() > Queue.Now))
            {
                report(service + " • consulta local suspensa pela agenda ou intervalo do servidor.");
                continue;
            }
            long cursor = queue.Position(service).cursor;
            queue.SavePage(service, new(cursor, service == "SC NF-e" ? TimeSpan.FromHours(12) : TimeSpan.FromMinutes(70), []));
            try
            {
                var page = await Distribution.Fetch(client, service, p.Binding.TaxId, p.Uf, cursor, ct);
                queue.SavePage(service, page, p.Binding.TaxId, p.AutoScience);
                report($"{service} • {page.Documents.Count} documento(s), NSU {page.Cursor}.");
            }
            catch (Exception ex) when (ex is not OperationCanceledException || !ct.IsCancellationRequested) { report(service + " • " + ex.Message); }
        }
        if (!maySign || policy.GetProperty("NF-e").GetProperty("enabled").GetBoolean()) return;
        for (int i = 0; i < 25 && queue.NextScience() is string key; i++)
        {
            ct.ThrowIfCancellationRequested();
            var prepared = Science.Prepare(cert, key, p.Binding.TaxId, DateTimeOffset.Now);
            queue.MarkSending(prepared);
            try
            {
                var result = await Science.Send(client, prepared, ct);
                queue.FinishScience(key, result.State, result.Receipt);
                report("Ciência " + key + " • " + result.State);
            }
            catch (Exception ex) when (ex is not OperationCanceledException || !ct.IsCancellationRequested)
            {
                report("Ciência " + key + " • retorno pendente de conciliação: " + ex.Message);
                break;
            }
        }
    }
}
