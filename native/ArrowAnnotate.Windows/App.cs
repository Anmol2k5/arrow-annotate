using System.Windows;

namespace ArrowAnnotate.Windows;

internal static class App
{
    [STAThread]
    public static int Main(string[] args)
    {
        if (args.Length > 0 && args[0] == "--smoke-test")
        {
            if (args.Length > 2 || (args.Length == 2 && args[1] != "--clipboard")) return 64;
            return NativeSmokeTest.Run(useSystemClipboard: args.Length == 2);
        }
        var app = new Application { ShutdownMode = ShutdownMode.OnMainWindowClose };
        return app.Run(new MainWindow());
    }
}
