// Windows .NET Framework 4.8 GUI bootstrap. Nothing on the command line can arm a show.
using System;
using System.IO;
using System.IO.Compression;
using System.Diagnostics;
using System.Reflection;
using System.Threading;
using System.Windows.Forms;

internal static class Night
{
    [STAThread]
    static void Main()
    {
        string room = Environment.GetEnvironmentVariable("STAGE_BILI_ROOM_ID") ?? "";
        if (!System.Text.RegularExpressions.Regex.IsMatch(room, @"\A[1-9][0-9]{0,19}\z"))
            room = "Unconfigured";
        bool owner;
        using (var gate = new Mutex(true, @"Local\Xiaoshuang" + room + "Harbor", out owner))
        {
            if (!owner)
            {
                MessageBox.Show("小双直播间控制台已打开，请切回已有窗口。", "小双直播间");
                return;
            }
            string folder = null;
            try
            {
                string local = Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData);
                string python = Path.Combine(local, @"Programs\Python\Python312\pythonw.exe");
                if (!File.Exists(python))
                    python = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.ProgramFiles), @"Python312\pythonw.exe");
                bool usePyw = !File.Exists(python);
                if (usePyw)
                {
                    python = Path.Combine(local, @"Programs\Python\Launcher\pyw.exe");
                    if (!File.Exists(python))
                        python = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.Windows), "pyw.exe");
                    if (!File.Exists(python)) throw new FileNotFoundException();
                }
                folder = Path.Combine(local, "Xiaoshuang", "Harbor", Guid.NewGuid().ToString("N"));
                Directory.CreateDirectory(folder);
                using (var bytes = Assembly.GetExecutingAssembly().GetManifestResourceStream("Night.zip"))
                using (var archive = new ZipArchive(bytes, ZipArchiveMode.Read))
                {
                    foreach (ZipArchiveEntry entry in archive.Entries)
                    {
                        string path = Path.GetFullPath(Path.Combine(folder, entry.FullName));
                        if (!path.StartsWith(folder + Path.DirectorySeparatorChar, StringComparison.OrdinalIgnoreCase))
                            throw new InvalidDataException();
                        Directory.CreateDirectory(Path.GetDirectoryName(path));
                        using (var stream = entry.Open())
                        using (var target = new FileStream(path, FileMode.CreateNew, FileAccess.Write))
                            stream.CopyTo(target);
                    }
                }
                var launch = new ProcessStartInfo(python, (usePyw ? "-3.12 " : "") + "-I -X utf8 \"" + Path.Combine(folder, "desk.py") + "\"");
                launch.WorkingDirectory = folder;
                launch.UseShellExecute = false;
                launch.EnvironmentVariables["XS_KIT_HOME"] = AppDomain.CurrentDomain.BaseDirectory;
                launch.CreateNoWindow = true;
                using (var child = Process.Start(launch))
                {
                    child.WaitForExit();
                    if (child.ExitCode != 0) throw new InvalidOperationException();
                }
            }
            catch (Exception error)
            {
                MessageBox.Show("启动失败，请确认本机已安装 Windows 64 位 Python 3.12（含 Tcl/Tk）并允许写入本地应用目录。\n" + error.GetType().Name, "小双直播间");
            }
            finally
            {
                try { if (folder != null) Directory.Delete(folder, true); } catch (IOException) {} catch (UnauthorizedAccessException) {}
                gate.ReleaseMutex();
            }
        }
    }
}
