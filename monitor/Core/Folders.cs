using SharpCompress.Readers;
using SharpCompress.Common;
namespace Escriture.Monitor;

public sealed class Folders
{
    static readonly string[] Extensions = [".xml", ".zip", ".rar", ".7z", ".tar", ".gz"];
    public static StringComparer PathComparer => OperatingSystem.IsWindows() ? StringComparer.OrdinalIgnoreCase : StringComparer.Ordinal;
    readonly Dictionary<string,(long,DateTime)> known = new(PathComparer);
    public async Task Scan(Profile profile, Queue queue, Action<string> report, CancellationToken ct)
    {
        foreach (string directory in profile.Folders)
        {
            try
            {
                var options = new EnumerationOptions { RecurseSubdirectories = true, AttributesToSkip = FileAttributes.ReparsePoint, IgnoreInaccessible = false };
                foreach (var file in new DirectoryInfo(directory).EnumerateFiles("*", options))
                {
                    ct.ThrowIfCancellationRequested();
                    if (!Extensions.Contains(file.Extension, StringComparer.OrdinalIgnoreCase)) continue;
                    var stamp = (file.Length, file.LastWriteTimeUtc);
                    if (DateTime.UtcNow - stamp.LastWriteTimeUtc < TimeSpan.FromSeconds(3) || known.GetValueOrDefault(file.FullName) == stamp) continue;
                    try
                    {
                        using var source = new FileStream(file.FullName, FileMode.Open, FileAccess.Read, FileShare.Read);
                        if (file.Extension.Equals(".xml", StringComparison.OrdinalIgnoreCase))
                            queue.Add(new(file.Name, await Content.Read(source, Content.Limit, ct)));
                        else await Archive(source, file.Name, queue, ct);
                        known[file.FullName] = stamp;
                    }
                    catch (Exception ex) when (ex is not OperationCanceledException) { report(file.Name + " — " + ex.Message); }
                }
            }
            catch (Exception ex) when (ex is not OperationCanceledException) { report(directory + " — " + ex.Message); }
        }
    }
    static async Task Archive(Stream stream, string filename, Queue queue, CancellationToken ct)
    {
        if (stream.Length > 64L * 1024 * 1024) throw new InvalidDataException("Pacote superior a 64 MiB.");
        using var reader = ReaderFactory.OpenReader(stream);
        int entries = 0, remaining = 64 * 1024 * 1024, captured = 0;
        while (reader.MoveToNextEntry())
        {
            ct.ThrowIfCancellationRequested();
            if (++entries > 1000) throw new InvalidDataException("Limite de entradas do pacote excedido.");
            var entry = reader.Entry;
            if (entry.IsDirectory) continue;
            if (entry.Size > remaining || entry.IsEncrypted) throw new InvalidDataException("Pacote excede o limite ou requer senha.");
            string name = Path.GetFileName((entry.Key ?? "").Replace('\\', '/'));
            if (name.Length == 0 && filename.EndsWith(".gz", StringComparison.OrdinalIgnoreCase)) name = Path.GetFileNameWithoutExtension(filename);
            bool xml = name.EndsWith(".xml", StringComparison.OrdinalIgnoreCase);
            using var part = reader.OpenEntryStream();
            if (!xml)
            {
                remaining -= await Content.CopyBounded(part, Stream.Null, remaining, ct);
                continue;
            }
            var bytes = await Content.Read(part, Math.Min(Content.Limit, remaining), ct);
            remaining -= bytes.Length;
            queue.Add(new(name, bytes));
            captured++;
        }
        if (captured == 0) throw new InvalidDataException("Nenhum XML encontrado no pacote.");
    }
}
