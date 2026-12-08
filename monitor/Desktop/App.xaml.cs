using System.IO;
using System.Diagnostics;
using System.ServiceProcess;
using System.Windows;
using System.Windows.Threading;
using Forms = System.Windows.Forms;

namespace Escriture.Monitor.Desktop;

public partial class App : System.Windows.Application
{
    Mutex? mutex;
    EventWaitHandle? activate;
    Forms.NotifyIcon? tray;
    readonly DispatcherTimer timer = new() { Interval = TimeSpan.FromSeconds(2) };
    bool leaving;
    readonly CancellationTokenSource browserStop = new();
    protected override void OnStartup(StartupEventArgs e)
    {
        base.OnStartup(e);
        if (e.Args.Contains("--service"))
        {
            using var service = new CollectorService();
            ServiceBase.Run(service);
            Shutdown(); return;
        }
        if (e.Args.Contains("--update"))
        {
            try { Shutdown(Task.Run(Updater.Check).GetAwaiter().GetResult()); }
            catch (Exception ex) { Updater.Report(ex.Message); Shutdown(1); }
            return;
        }
        mutex = new Mutex(true, @"Local\Escriture.Monitor.Desktop", out bool owner);
        if (!owner)
        {
            if (!e.Args.Contains("--minimizado") && EventWaitHandle.TryOpenExisting(@"Local\Escriture.Monitor.Abrir",out var signal))
                using (signal) signal.Set();
            Shutdown(); return;
        }
        activate = new EventWaitHandle(false, EventResetMode.AutoReset, @"Local\Escriture.Monitor.Abrir");
        var panel = new MainWindow();
        MainWindow = panel;
        var menu = new Forms.ContextMenuStrip();
        menu.Items.Add("Abrir Escriture Monitor",null,(_,_)=>OpenPanel());
        var pause = menu.Items.Add("Pausar coleta",null,(_,_)=>panel.TogglePause());
        menu.Opening += (_,_)=> pause.Text = File.Exists(CollectorService.PauseFile) ? "Retomar coleta" : "Pausar coleta";
        menu.Items.Add("Verificar atualizações",null,(_,_)=>panel.RequestUpdate());
        menu.Items.Add(new Forms.ToolStripSeparator());
        menu.Items.Add("Sair da bandeja",null,(_,_)=>ExitTray());
        tray = new Forms.NotifyIcon { Icon=System.Drawing.Icon.ExtractAssociatedIcon(Environment.ProcessPath!),
            Text="Escriture Monitor",ContextMenuStrip=menu,Visible=true };
        tray.DoubleClick += (_,_)=>OpenPanel();
        panel.Closing += (_,args)=>{ if (!leaving) { args.Cancel=true; panel.Hide(); } };
        panel.StateChanged += (_,_)=>{ if (panel.WindowState==WindowState.Minimized) panel.Hide(); };
        SessionEnding += (_,_)=>leaving=true;
        timer.Tick += (_,_)=>{
            var marker = Path.Combine(Settings.InstallRoot,"manutencao");
            if (File.Exists(marker) && panel.PrepareToClose())
            {
                ExitTray(); return;
            }
            if (activate.WaitOne(0)) OpenPanel();
            panel.RefreshService();
        };
        timer.Start();
        if (panel.IsEnabled)
            _ = Task.Run(() => NfceTrayCollector.Run(Dispatcher,
                (id, info) => Dispatcher.InvokeAsync(() => panel.NfceStatus(id,info)), browserStop.Token));
        if (panel.NeedsCompany || !e.Args.Contains("--minimizado")) OpenPanel();
    }
    void OpenPanel()
    {
        MainWindow.Show(); if (MainWindow.WindowState==WindowState.Minimized) MainWindow.WindowState=WindowState.Normal;
        MainWindow.Activate();
    }
    void ExitTray() { leaving=true; Shutdown(); }
    protected override void OnExit(ExitEventArgs e)
    {
        browserStop.Cancel();
        timer.Stop(); tray?.Dispose(); activate?.Dispose(); mutex?.Dispose();
        base.OnExit(e);
    }
}
