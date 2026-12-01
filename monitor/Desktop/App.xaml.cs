using System.Windows;
namespace Escriture.Monitor.Desktop;
public partial class App : Application
{
    Mutex? mutex;
    protected override void OnStartup(StartupEventArgs e)
    {
        mutex = new Mutex(true, "Local\\Escriture.Monitor.Desktop", out bool owner);
        if (!owner) { Shutdown(); return; }
        base.OnStartup(e);
    }
}
