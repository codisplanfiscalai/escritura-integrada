using System.IO;
using System.Windows;
using System.Windows.Controls;
using System.Threading.Channels;

namespace Escriture.Monitor.Desktop;

public partial class MainWindow : Window
{
    readonly CancellationTokenSource stop = new();
    readonly Channel<bool> wake = Channel.CreateBounded<bool>(1);
    readonly List<FileSystemWatcher> watchers = [];
    List<Saved> profiles = [];
    readonly Runner runner = new();
    bool saving;
    readonly SemaphoreSlim cycleLock = new(1);
    public MainWindow()
    {
        InitializeComponent();
        if (Environment.GetCommandLineArgs().Contains("--minimizado")) WindowState = WindowState.Minimized;
        try
        {
            profiles = Settings.Load();
            Certificates.ItemsSource = Settings.Certificates();
            Refresh(null);
            Watch();
            Loaded += async (_, _) => await Work();
        }
        catch (Exception ex) { Status.Text = ex.Message; IsEnabled = false; }
        Closed += (_, _) => { stop.Cancel(); foreach (var watcher in watchers) watcher.Dispose(); };
    }
    void Refresh(Saved? selected)
    {
        Profiles.ItemsSource = null;
        Profiles.ItemsSource = profiles;
        Profiles.SelectedItem = selected ?? profiles.FirstOrDefault();
        if (Profiles.SelectedItem == null) Clear();
    }
    CheckBox[] ServiceBoxes => [Nfe, Cte, Nfse, RsNfe, RsNfce, RsCte, ScNfe];
    void Clear()
    {
        Origin.Text = ""; Token.Clear(); Paths.Text = ""; Uf.Text = "";
        Local.IsChecked = true; AutoScience.IsChecked = true; Certificates.SelectedIndex = -1;
        foreach (var box in ServiceBoxes) box.IsChecked = false;
    }
    void NewProfile(object sender, RoutedEventArgs args) { Profiles.SelectedIndex = -1; Clear(); }
    void SelectProfile(object sender, SelectionChangedEventArgs args)
    {
        if (Profiles.SelectedItem is not Saved selected) return;
        var p = selected.Profile;
        Origin.Text = p.Origin; Token.Clear(); Paths.Text = string.Join(Environment.NewLine, p.Folders);
        AutoScience.IsChecked = p.AutoScience; Local.IsChecked = p.Local; Server.IsChecked = !p.Local; Uf.Text = p.Uf;
        Certificates.SelectedItem = Certificates.Items.OfType<CertificateOption>().FirstOrDefault(c => c.Thumbprint == p.Certificate);
        for (int i = 0; i < ServiceBoxes.Length; i++) ServiceBoxes[i].IsChecked = p.Services.Contains(Distribution.Services[i]);
    }
    async void Save(object sender, RoutedEventArgs args)
    {
        if (saving) return;
        saving = true;
        IsEnabled = false;
        await cycleLock.WaitAsync();
        try
        {
            var old = Profiles.SelectedItem as Saved;
            string token = Token.Password.Trim();
            if (token.Length == 0 && old != null)
            {
                if (new Uri(Origin.Text.Trim()).GetLeftPart(UriPartial.Authority) != new Uri(old.Profile.Origin).GetLeftPart(UriPartial.Authority)) throw new InvalidDataException("Informe um novo token para outro endereço.");
                token = old.Token();
            }
            if (token.Length == 0) throw new InvalidDataException("Informe o token.");
            using var api = new Gateway(Origin.Text.Trim(), token);
            var binding = await api.Identify(stop.Token);
            if (old != null && (old.Profile.Binding != binding || new Uri(old.Profile.Origin) != api.Origin))
                throw new InvalidDataException("Para outro vínculo, use Nova instalação. A fila pertence ao vínculo original.");
            string[] paths = Paths.Text.Split(['\r','\n'], StringSplitOptions.TrimEntries | StringSplitOptions.RemoveEmptyEntries)
                .Select(Path.GetFullPath).Distinct(StringComparer.OrdinalIgnoreCase).ToArray();
            if (paths.Any(d => !Directory.Exists(d))) throw new InvalidDataException("Confira as pastas de captura informadas.");
            bool local = Local.IsChecked == true;
            string[] services = Distribution.Services.Where((_, i) => ServiceBoxes[i].IsChecked == true).ToArray();
            var cert = Certificates.SelectedItem as CertificateOption;
            string uf = Uf.Text.Trim();
            if (local && services.Length > 0 && cert == null) throw new InvalidDataException("Selecione o certificado para a consulta fiscal local.");
            if (local && services.Any(s => s != "NFS-e") && !"11 12 13 14 15 16 17 21 22 23 24 25 26 27 28 29 31 32 33 35 41 42 43 50 51 52 53".Split().Contains(uf))
                throw new InvalidDataException("Informe o código IBGE da UF.");
            if (local && services.Any(s => s.StartsWith("RS ") && uf != "43" || s.StartsWith("SC ") && uf != "42"))
                throw new InvalidDataException("Confira a UF para os serviços de contabilidade do RS ou SC.");
            var profile = new Profile(api.Origin.AbsoluteUri, binding, paths, local, cert?.Thumbprint ?? "", uf, services, AutoScience.IsChecked == true);
            var saved = Saved.Create(profile, token);
            var updated = profiles.Where(s => s.Key != saved.Key).Append(saved).ToList();
            Settings.Save(updated);
            profiles = updated; Refresh(saved); Watch(); wake.Writer.TryWrite(true);
            Status.Text = "Vínculo validado e configuração salva para " + binding.TaxId;
        }
        catch (Exception ex) { Status.Text = ex.Message; }
        finally { cycleLock.Release(); saving = false; IsEnabled = true; }
    }
    void Watch()
    {
        foreach (var watcher in watchers) watcher.Dispose();
        watchers.Clear();
        foreach (string folder in profiles.SelectMany(p => p.Profile.Folders).Distinct(StringComparer.OrdinalIgnoreCase))
        {
            try
            {
                var watcher = new FileSystemWatcher(folder) { IncludeSubdirectories = true, NotifyFilter = NotifyFilters.FileName | NotifyFilters.LastWrite };
                watcher.Created += (_, _) => wake.Writer.TryWrite(true);
                watcher.Renamed += (_, _) => wake.Writer.TryWrite(true);
                watcher.Changed += (_, _) => wake.Writer.TryWrite(true);
                watcher.Error += (_, _) => wake.Writer.TryWrite(true);
                watchers.Add(watcher); watcher.EnableRaisingEvents = true;
            }
            catch (Exception ex) { Log(folder + " — " + ex.Message); }
        }
    }
    void Log(string message)
    {
        Activity.Items.Insert(0, DateTime.Now.ToString("HH:mm:ss") + "  " + message);
        if (Activity.Items.Count > 250) Activity.Items.RemoveAt(250);
    }
    async Task Work()
    {
        var ct = stop.Token;
        try
        {
            while (!ct.IsCancellationRequested)
            {
                await cycleLock.WaitAsync(ct);
                try
                {
                var snapshot = profiles.ToList();
                var rows = await Task.Run(() => runner.Cycle(snapshot, msg => Dispatcher.BeginInvoke(() => Log(msg)), ct), ct);
                Files.ItemsSource = rows;
                }
                finally { cycleLock.Release(); }
                using var timer = CancellationTokenSource.CreateLinkedTokenSource(ct);
                timer.CancelAfter(TimeSpan.FromSeconds(30));
                try { await wake.Reader.ReadAsync(timer.Token); }
                catch (OperationCanceledException) when (!ct.IsCancellationRequested) { }
                await Task.Delay(TimeSpan.FromSeconds(3), ct);
            }
        }
        catch (OperationCanceledException) when (ct.IsCancellationRequested) { }
        catch (Exception ex) { Status.Text = ex.Message; }
    }
}
