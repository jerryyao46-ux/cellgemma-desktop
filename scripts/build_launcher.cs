using System;
using System.Diagnostics;
using System.IO;
using System.Runtime.InteropServices;
using System.Text;
using System.Windows.Forms;
using System.Reflection;
[assembly: AssemblyTitle("CellGemma Desktop")]
[assembly: AssemblyDescription("Offline Windows desktop launcher with an isolated bundled Python runtime")]
[assembly: AssemblyProduct("CellGemma Desktop")]
[assembly: AssemblyVersion("1.1.1.0")]
[assembly: AssemblyFileVersion("1.1.1.0")]

internal static class Launcher
{
    [StructLayout(LayoutKind.Sequential)] private struct IO_COUNTERS { public ulong ReadOperationCount, WriteOperationCount, OtherOperationCount, ReadTransferCount, WriteTransferCount, OtherTransferCount; }
    [StructLayout(LayoutKind.Sequential)] private struct BASIC_LIMIT { public long PerProcessUserTimeLimit, PerJobUserTimeLimit; public uint LimitFlags; public UIntPtr MinimumWorkingSetSize, MaximumWorkingSetSize; public uint ActiveProcessLimit; public UIntPtr Affinity; public uint PriorityClass, SchedulingClass; }
    [StructLayout(LayoutKind.Sequential)] private struct EXTENDED_LIMIT { public BASIC_LIMIT BasicLimitInformation; public IO_COUNTERS IoInfo; public UIntPtr ProcessMemoryLimit, JobMemoryLimit, PeakProcessMemoryUsed, PeakJobMemoryUsed; }
    [DllImport("kernel32.dll", CharSet=CharSet.Unicode)] private static extern IntPtr CreateJobObject(IntPtr security, string name);
    [DllImport("kernel32.dll")] private static extern bool SetInformationJobObject(IntPtr job, int kind, ref EXTENDED_LIMIT info, uint size);
    [DllImport("kernel32.dll")] private static extern bool AssignProcessToJobObject(IntPtr job, IntPtr process);
    [DllImport("kernel32.dll")] private static extern bool CloseHandle(IntPtr handle);

    // Quote according to CommandLineToArgvW, including trailing backslashes.
    private static string Quote(string arg)
    {
        var result = new StringBuilder("\""); int slash = 0;
        foreach (char value in arg)
        {
            if (value == '\\') { slash++; continue; }
            if (value == '"') { result.Append('\\', slash * 2 + 1); result.Append('"'); slash = 0; continue; }
            result.Append('\\', slash); slash = 0; result.Append(value);
        }
        result.Append('\\', slash * 2); return result.Append('"').ToString();
    }

    [STAThread]
    private static int Main(string[] args)
    {
        string root = AppDomain.CurrentDomain.BaseDirectory;
        string python = Path.Combine(root, "runtime", "pythonw.exe");
        string entry = Path.Combine(root, "main.py");
        IntPtr job = IntPtr.Zero;
        try
        {
            if (!File.Exists(python) || !File.Exists(entry))
                throw new FileNotFoundException("请保留完整 CellGemma Desktop 目录；主程序需要同目录的 runtime、cellgemma 和 web 文件夹。");
            var arguments = new StringBuilder("-I "); arguments.Append(Quote(entry));
            foreach (string arg in args) arguments.Append(' ').Append(Quote(arg));
            var start = new ProcessStartInfo(python, arguments.ToString());
            start.UseShellExecute = false;
            start.CreateNoWindow = true;
            start.WorkingDirectory = root;
            foreach (string name in new [] { "PYTHONHOME", "PYTHONPATH", "PYTHONUSERBASE", "VIRTUAL_ENV", "CONDA_PREFIX", "QT_PLUGIN_PATH", "QT_QPA_PLATFORM_PLUGIN_PATH", "QML2_IMPORT_PATH", "QTWEBENGINEPROCESS_PATH" })
                start.EnvironmentVariables.Remove(name);
            start.EnvironmentVariables["PYTHONNOUSERSITE"] = "1";
            start.EnvironmentVariables["PYTHONUTF8"] = "1";
            start.EnvironmentVariables["HF_HUB_DISABLE_TELEMETRY"] = "1";
            start.EnvironmentVariables["HF_HUB_DISABLE_IMPLICIT_TOKEN"] = "1";
            job = CreateJobObject(IntPtr.Zero, null);
            if (job != IntPtr.Zero)
            {
                var limit = new EXTENDED_LIMIT(); limit.BasicLimitInformation.LimitFlags = 0x2000;
                if (!SetInformationJobObject(job, 9, ref limit, (uint)Marshal.SizeOf(typeof(EXTENDED_LIMIT)))) { CloseHandle(job); job = IntPtr.Zero; }
            }
            using (var process = Process.Start(start))
            {
                if (job != IntPtr.Zero) AssignProcessToJobObject(job, process.Handle);
                process.WaitForExit(); return process.ExitCode;
            }
        }
        catch (Exception error)
        {
            try { File.WriteAllText(Path.Combine(root, "launcher-error.txt"), error.ToString(), Encoding.UTF8); } catch {}
            MessageBox.Show(error.Message, "CellGemma Desktop", MessageBoxButtons.OK, MessageBoxIcon.Error);
            return 1;
        }
        finally { if (job != IntPtr.Zero) CloseHandle(job); }
    }
}
