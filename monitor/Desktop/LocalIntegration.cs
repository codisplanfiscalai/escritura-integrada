using System.IO;
using System.Windows;
using System.Windows.Controls;
using Microsoft.Win32;

namespace Escriture.Monitor.Desktop;

public partial class MainWindow
{
    Saved SelectedInstallation() => Profiles.SelectedItem as Saved ??
        throw new InvalidDataException("Selecione uma instalação vinculada na guia de configuração.");
    string? shown;
    void ShowLocalSources(object sender, RoutedEventArgs args)
    {
        try {
            var selected = SelectedInstallation();
            if (shown == selected.Key) return;
            using var q = new Queue(selected.QueueFile);
            Sources.ItemsSource = q.Sources().Where(s => s.Active).ToList();
            LocalPort.Text = LocalReceiver.Port(Settings.Home).ToString();
            shown = selected.Key;
        } catch (Exception ex) { Status.Text = ex.Message; }
    }
    void IssueLocalSource(object sender, RoutedEventArgs args)
    {
        try {
            using var q = new Queue(SelectedInstallation().QueueFile);
            string token = q.IssueSource(SourceName.Text, (string)Channel.SelectedValue);
            Sources.ItemsSource = q.Sources().Where(s=>s.Active).ToList();
            var box = new TextBox { Text=token, IsReadOnly=true, Margin=new Thickness(14), MinWidth=460 };
            var dialog = new Window { Owner=this, Title="Copie o token da origem", SizeToContent=SizeToContent.WidthAndHeight,
                WindowStartupLocation=WindowStartupLocation.CenterOwner, Content=box };
            dialog.Loaded += (_,_) => { box.Focus(); box.SelectAll(); };
            dialog.PreviewKeyDown += (_,e) => { if (e.Key==System.Windows.Input.Key.Escape) dialog.Close(); };
            dialog.ShowDialog();
            SourceName.Clear(); Status.Text="Origem cadastrada.";
        } catch (Exception ex) { Status.Text=ex.Message; }
    }
    void RevokeLocalSource(object sender, RoutedEventArgs args)
    {
        try {
            if (Sources.SelectedItem is not LocalSource source) return;
            if (MessageBox.Show(this,"Revogar o token de "+source.Name+"?", "Revogar origem", MessageBoxButton.YesNo,
                MessageBoxImage.Question, MessageBoxResult.No)!=MessageBoxResult.Yes) return;
            using var q=new Queue(SelectedInstallation().QueueFile);
            q.RevokeSource(source.Id);
            Sources.ItemsSource=q.Sources().Where(s=>s.Active).ToList(); Status.Text="Origem revogada.";
        } catch (Exception ex) { Status.Text=ex.Message; }
    }
    async void SaveLocalPort(object sender, RoutedEventArgs args)
    {
        try {
            if (!int.TryParse(LocalPort.Text,out int port) || port is <1024 or >65535) throw new ArgumentException("Informe uma porta entre 1024 e 65535.");
            using var lease=await Settings.Lock(stop.Token);
            var file=Path.Combine(Settings.Home,"porta-local"); File.WriteAllText(file+".tmp",port.ToString()); File.Move(file+".tmp",file,true);
            Status.Text="Porta salva para o próximo ciclo do Monitor.";
        } catch (Exception ex) { Status.Text=ex.Message; }
    }
    async void ImportSyncQueue(object sender, RoutedEventArgs args)
    {
        if (saving) return;
        try {
            var selected=SelectedInstallation();
            var dialog=new OpenFileDialog { Title="Fila do Escritura Sync • "+selected.Profile.Binding.TaxId,
                Filter="Fila do Sync (fila.db)|fila.db|Banco SQLite (*.db)|*.db", CheckFileExists=true };
            var previous=Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),"EscrituraSync");
            if (Directory.Exists(previous)) dialog.InitialDirectory=previous;
            if (dialog.ShowDialog(this)!=true) return;
            saving=true; IsEnabled=false;
            using var lease=await Settings.Lock(stop.Token);
            var result=await Task.Run(()=> { using var q=new Queue(selected.QueueFile); return q.ImportSync(dialog.FileName,selected.Profile,stop.Token); });
            shown=null; Status.Text=result.ToString();
        } catch (Exception ex) { Status.Text=ex.Message; }
        finally { saving=false; IsEnabled=true; }
    }
}
