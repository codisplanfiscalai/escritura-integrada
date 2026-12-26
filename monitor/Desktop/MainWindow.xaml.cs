using System.IO;
using XmlContent = Escriture.Monitor.Content;
using System.Windows;
using System.Windows.Controls;
using System.Diagnostics;
using System.ServiceProcess;
using System.Text.Json;

namespace Escriture.Monitor.Desktop;

public partial class MainWindow : Window
{
    readonly Dictionary<string,string> portalStatus = new();
    readonly CancellationTokenSource stop = new();
    List<Saved> profiles = [];
    DateTime lastSnapshot;
    bool saving;
    public bool PrepareToClose()
    {
        stop.Cancel();
        return !saving;
    }
    public MainWindow()
    {
        InitializeComponent();
        Closed += (_,_) => stop.Cancel();
        CertificatesLabel.Text = Settings.Dedicated ? "Certificado do computador (chave acessível ao serviço)" : "Certificado da conta Windows do serviço";
        try
        {
            if (!Settings.Dedicated && !Settings.Owner)
                throw new UnauthorizedAccessException("Abra a bandeja na conta Windows selecionada na instalação.");
            profiles = Settings.Load();
            Certificates.ItemsSource = Settings.Certificates();
            Refresh(null);
            if (Settings.Owner) _ = ImportPrevious();
        }
        catch (Exception ex) { Status.Text=ex.Message; IsEnabled=false; }
    }
    async Task ImportPrevious()
    {
        try
        {
            using var lease = await Settings.Lock(stop.Token);
            Settings.ImportPrevious();
            Settings.ImportEnrollment();
            profiles=Settings.Load(); Refresh(null);
        }
        catch (OperationCanceledException) when(stop.IsCancellationRequested) { }
        catch (Exception ex) { Status.Text="Migração da instalação anterior: "+ex.Message; }
    }
    void Refresh(Saved? selected)
    {
        Profiles.ItemsSource = null;
        Profiles.ItemsSource = profiles;
        Profiles.SelectedItem = selected ?? profiles.FirstOrDefault();
        if (Profiles.SelectedItem == null) Clear();
    }
    public bool NeedsCompany => IsEnabled && (profiles.Count == 0 || File.Exists(Settings.ReviewFile));
    CheckBox[] ServiceBoxes => [Nfe, Cte, Nfse, RsNfe, RsNfce, RsCte, ScNfe];
    void Clear()
    {
        LocalFiscalSettings.Visibility = Visibility.Visible;
        Origin.IsReadOnly = false; Origin.Text = Settings.Origin; Token.Clear(); Paths.Text = ""; Uf.Text = "";
        Local.IsChecked = true; AutoScience.IsChecked = true; Certificates.SelectedIndex = -1;
        foreach (var box in ServiceBoxes) box.IsChecked = false;
    }
    void CheckNfceCertificate(object sender, RoutedEventArgs args)
    {
        if (Profiles.SelectedItem is not Saved p) { NfceHealth.Text="Selecione a instalação em Empresas e fontes."; return; }
        try {
            using var cert=Settings.Certificate(p.Profile.Certificate);
            var health=NfceKeyWorker.CheckCertificate(cert);
            NfceHealth.Text=health=="ready" ? "A1 acessível nesta sessão. O lote valida o download no portal automaticamente." : "O certificado selecionado não está disponível para uso nesta sessão.";
        } catch (Exception) { NfceHealth.Text="O certificado ou a chave privada está indisponível nesta conta do Windows."; }
    }
    async void CompareNfceOriginal(object sender,RoutedEventArgs args)
    {
        if (Profiles.SelectedItem is not Saved saved || saved.Profile.Uf!="29")
        { NfceReferenceResult.Text="Selecione uma instalação da Bahia em Empresas e fontes."; return; }
        var choose = new Microsoft.Win32.OpenFileDialog { Filter="XML de NFC-e (*.xml)|*.xml", Title="XML original de referência do estabelecimento" };
        if (choose.ShowDialog(this)!=true) return;
        var button=(System.Windows.Controls.Button)sender;
        string owner=Guid.NewGuid().ToString("N");
        NfceStationSlot? slot=null;
        button.IsEnabled=false;
        try
        {
            using var f=File.OpenRead(choose.FileName);
            byte[] reference=await XmlContent.Read(f,XmlContent.Limit,stop.Token);
            var (key,period)=NfceOriginal.Reference(reference,saved.Profile.Binding.TaxId);
            using var cert=Settings.Certificate(saved.Profile.Certificate);
            if (NfceKeyWorker.CheckCertificate(cert)!="ready") throw new NfcePortalFailure("nfce_certificate_unavailable");
            var gate=new NfceStationSlot(Settings.Home);
            if (!gate.Take(owner)) { NfceReferenceResult.Text="Já existe uma consulta ou um intervalo de espera na estação."; return; }
            slot=gate;
            NfceReferenceResult.Text="Consultando a chave do XML de referência com o A1 da estação…";
            var portal=new NfceBrowserSession(Dispatcher,saved.Key);
            var bytes=await portal.Obtain(new("",key,period,0,"",owner),cert,stop.Token);
            NfceReferenceResult.Text=bytes.AsSpan().SequenceEqual(reference)
                ? $"XML obtido da SVRS e idêntico à referência. {bytes.Length} bytes. SHA-256 {XmlContent.Hash(bytes)}."
                : $"O XML obtido diverge da referência. SHA-256 recebido {XmlContent.Hash(bytes)}.";
        }
        catch (NfcePortalFailure e) { NfceReferenceResult.Text="Validação interrompida: "+e.Code; if(slot!=null) { slot.Release(owner,Math.Max(5,e.RetryAfter)); slot=null; } }
        catch (Exception e) when (!stop.IsCancellationRequested) { NfceReferenceResult.Text="Falha ao conferir o original: "+e.Message; }
        catch (OperationCanceledException) when (stop.IsCancellationRequested) { }
        finally { slot?.Release(owner,5); button.IsEnabled=true; }
    }

    internal void NfceStatus(string id, string info)
    {
        portalStatus[id]=info;
        if (Profiles.SelectedItem is Saved selected && selected.Key==id) NfceHealth.Text=info;
    }
    void NewProfile(object sender, RoutedEventArgs args) { Profiles.SelectedIndex = -1; Clear(); }
    void SelectProfile(object sender, SelectionChangedEventArgs args)
    {
        if (Profiles.SelectedItem is not Saved selected) return;
        NfceHealth.Text=portalStatus.GetValueOrDefault(selected.Key, "Aguardando coleta nesta estação.");
        var p = selected.Profile;
        LocalFiscalSettings.Visibility = p.Managed ? Visibility.Collapsed : Visibility.Visible;
        Origin.IsReadOnly = true; Origin.Text = p.Origin; Token.Clear(); Paths.Text = string.Join(Environment.NewLine, p.Folders);
        AutoScience.IsChecked = p.AutoScience; Local.IsChecked = p.Local; Server.IsChecked = !p.Local; Uf.Text = p.Uf;
        Certificates.SelectedItem = Certificates.Items.OfType<CertificateOption>().FirstOrDefault(c => c.Thumbprint == p.Certificate);
        for (int i = 0; i < ServiceBoxes.Length; i++) ServiceBoxes[i].IsChecked = p.Services.Contains(Distribution.Services[i]);
    }
    async void Save(object sender, RoutedEventArgs args)
    {
        if (saving) return;
        saving = true;
        IsEnabled = false;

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
            Uf.Text = api.StateCode;
            if (old == null && System.Windows.MessageBox.Show(this,
                $"Empresa: {api.CompanyName}\nCNPJ do estabelecimento: {binding.TaxId}\nUF (IBGE): {api.StateCode}\n\nVincular esta empresa ao Monitor?",
                "Configuração inicial da empresa", MessageBoxButton.YesNo, MessageBoxImage.Question, MessageBoxResult.No) != MessageBoxResult.Yes)
                return;
            LocalFiscalSettings.Visibility = api.Policy != null ? Visibility.Collapsed : Visibility.Visible;
            string[] paths = Paths.Text.Split(['\r','\n'], StringSplitOptions.TrimEntries | StringSplitOptions.RemoveEmptyEntries)
                .Select(Path.GetFullPath).Distinct(StringComparer.OrdinalIgnoreCase).ToArray();
            if (api.Policy?.Folders is string[] requested && !requested.SequenceEqual(paths, StringComparer.OrdinalIgnoreCase))
            {
                string locations = requested.Length == 0 ? "Desativar a captura de pastas" : string.Join(Environment.NewLine, requested);
                if (System.Windows.MessageBox.Show(this, "A empresa solicitou as seguintes pastas no portal:" +
                    Environment.NewLine + locations + Environment.NewLine + "Aplicar neste computador?",
                    "Pastas do Monitor Escriture", MessageBoxButton.YesNo, MessageBoxImage.Question, MessageBoxResult.No) == MessageBoxResult.Yes)
                    paths = requested;
            }
            if (paths.Any(d => !Directory.Exists(d))) throw new InvalidDataException("Confira as pastas de captura informadas.");
            bool local = api.Policy != null ? api.Policy.Mode == "local" : Local.IsChecked == true;
            string[] services = api.Policy?.Services ?? Distribution.Services.Where((_, i) => ServiceBoxes[i].IsChecked == true).ToArray();
            var cert = Certificates.SelectedItem as CertificateOption;
            string uf = api.StateCode;
            if (local && (services.Length > 0 || api.Policy?.Nfce?.Enabled == true) && cert == null) throw new InvalidDataException("Selecione o certificado para a consulta fiscal local.");
            if (local && services.Any(s => s != "NFS-e") && !"11 12 13 14 15 16 17 21 22 23 24 25 26 27 28 29 31 32 33 35 41 42 43 50 51 52 53".Split().Contains(uf))
                throw new InvalidDataException("Preencha a UF no cadastro do estabelecimento no Escriture.");
            if (local && services.Any(s => s.StartsWith("RS ") && uf != "43" || s.StartsWith("SC ") && uf != "42"))
                throw new InvalidDataException("Confira a UF para os serviços de contabilidade do RS ou SC.");
            var profile = new Profile(api.Origin.AbsoluteUri, binding, paths, local, cert?.Thumbprint ?? "", uf, services, api.Policy?.Science ?? (AutoScience.IsChecked == true), api.Policy != null);
            var saved = Saved.Create(profile, token);
            using var lease = await Settings.Lock(stop.Token);
            var updated = Settings.Load().Where(s => s.Key != saved.Key).Append(saved).ToList();
            Settings.Save(updated);
            File.Delete(Settings.ReviewFile);
            profiles = updated; Refresh(saved);
            Status.Text = "Vínculo validado e configuração salva para " + binding.TaxId;
        }
        catch (Exception ex) { Status.Text = ex.Message; }
        finally { saving = false; IsEnabled = true; }
    }
    public void RefreshService()
    {
        try
        {
            using var service = new ServiceController(CollectorService.NameInWindows);
            ServiceState.Text = service.Status == ServiceControllerStatus.Running
                ? (File.Exists(CollectorService.PauseFile) ? "Serviço em execução • coleta pausada" : "Serviço em execução")
                : "Serviço Windows • " + service.Status;
            var stamp = File.GetLastWriteTimeUtc(CollectorService.SnapshotFile);
            if (!File.Exists(CollectorService.SnapshotFile) || stamp == lastSnapshot) return;
            using var input = new FileStream(CollectorService.SnapshotFile,FileMode.Open,FileAccess.Read,FileShare.ReadWrite|FileShare.Delete);
            var snapshot = JsonSerializer.Deserialize<ServiceSnapshot>(input);
            if (snapshot == null) return;
            Files.ItemsSource=snapshot.Files; Activity.ItemsSource=snapshot.Activity; lastSnapshot=stamp;
            if (snapshot.State == "Falha na coleta") ServiceState.Text += " • confira a atividade";
        }
        catch (IOException) { }
        catch (Exception ex) { ServiceState.Text = "Serviço indisponível • " + ex.Message; }
    }
    public void TogglePause()
    {
        try
        {
            if (File.Exists(CollectorService.PauseFile)) File.Delete(CollectorService.PauseFile);
            else File.WriteAllText(CollectorService.PauseFile,"");
            RefreshService();
        }
        catch (Exception ex) { Status.Text=ex.Message; }
    }
    public void RequestUpdate()
    {
        try
        {
            Process.Start(new ProcessStartInfo(Path.Combine(Environment.SystemDirectory,"schtasks.exe"),
                "/Run /TN EscritureMonitorUpdate") { UseShellExecute=true,Verb="runas",WindowStyle=ProcessWindowStyle.Hidden });
            Status.Text="Verificação de atualização solicitada.";
        }
        catch (Exception ex) { Status.Text=ex.Message; }
    }
}
