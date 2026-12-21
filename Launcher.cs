using System;
using System.IO;
using System.Windows.Forms;
using System.Diagnostics;
using System.Reflection;

[assembly: AssemblyTitle("MovaManga")]
[assembly: AssemblyProduct("MovaManga")]
[assembly: AssemblyVersion("1.0.0.0")]
class Launcher
{
    [STAThread]
    static void Main(string[] args)
    {
        try {
            string root = AppDomain.CurrentDomain.BaseDirectory;
            string python = Path.Combine(root, @"runtime\pythonw.exe");
            if (!File.Exists(python))
                throw new FileNotFoundException("Запустіть Setup.ps1 для встановлення локального середовища.");
            var info = new ProcessStartInfo(python);
            info.WorkingDirectory = root;
            info.UseShellExecute = false;
            info.Arguments = "app.py";
            foreach (string file in args)
                if (File.Exists(file))
                    info.Arguments += " \"" + Path.GetFullPath(file) + "\"";
            using (var child = Process.Start(info)) {
                child.WaitForExit();
                if (child.ExitCode != 0)
                    MessageBox.Show("Не вдалося запустити MovaManga. Перевірте наявність бібліотек за допомогою Setup.ps1.", "MovaManga");
            }
        }
        catch (Exception e) {
            MessageBox.Show(e.Message, "MovaManga");
        }
    }
}
