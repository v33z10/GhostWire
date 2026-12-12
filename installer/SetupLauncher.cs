using System;
using System.Diagnostics;
using System.IO;
using System.IO.Compression;
using System.Reflection;
using System.Text;
using System.Windows.Forms;

[assembly: AssemblyTitle("GhostWire Setup")]
[assembly: AssemblyProduct("GhostWire")]

internal static class SetupLauncher
{
    [STAThread]
    private static int Main(string[] args)
    {
        string directory = null;
        try
        {
            directory = ExtractSetup();

            var start = new ProcessStartInfo(Path.Combine(directory, "GhostWire-Setup.exe"));
            start.Arguments = string.Join(" ", Array.ConvertAll(args, QuoteArgument));
            start.WorkingDirectory = directory;
            start.UseShellExecute = false;
            start.EnvironmentVariables["GHOSTWIRE_SETUP_ORIGIN"] = AppDomain.CurrentDomain.BaseDirectory;
            using (Process setup = Process.Start(start))
            {
                setup.WaitForExit();
                return setup.ExitCode;
            }
        }
        catch (Exception error)
        {
            if (Array.IndexOf(args, "--silent") < 0)
                MessageBox.Show(error.Message, "GhostWire Setup", MessageBoxButtons.OK, MessageBoxIcon.Error);
            return 1;
        }
        finally
        {
            RemoveStaging(directory);
        }
    }

    private static string ExtractSetup()
    {
        string localAppData = Environment.GetEnvironmentVariable("LOCALAPPDATA");
        if (string.IsNullOrWhiteSpace(localAppData))
            localAppData = Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData);
        Func<string>[] roots = { () => localAppData, () => AppDomain.CurrentDomain.BaseDirectory, Path.GetTempPath };
        Exception lastError = null;
        foreach (Func<string> getRoot in roots)
        {
            string staging = null;
            bool extracted = false;
            try
            {
                string root = getRoot();
                if (string.IsNullOrWhiteSpace(root) || !Directory.Exists(root))
                    continue;
                staging = Path.Combine(Path.GetFullPath(root), "GhostWire-Setup-" + Guid.NewGuid().ToString("N"));
                Directory.CreateDirectory(staging);
                using (Stream payload = Assembly.GetExecutingAssembly().GetManifestResourceStream("GhostWire.Setup.zip"))
                using (var archive = new ZipArchive(payload, ZipArchiveMode.Read))
                    archive.ExtractToDirectory(staging);
                extracted = true;
                return staging;
            }
            catch (IOException error)
            {
                lastError = error;
            }
            catch (UnauthorizedAccessException error)
            {
                lastError = error;
            }
            finally
            {
                if (!extracted)
                    RemoveStaging(staging);
            }
        }

        string message = System.Globalization.CultureInfo.CurrentUICulture.TwoLetterISOLanguageName == "ru"
            ? "Windows не разрешила распаковать установщик. Сохраните EXE в доступную для записи папку и запустите его оттуда."
            : "Windows did not let Setup unpack its files. Save the EXE to a writable folder and run it from there.";
        throw new IOException(message, lastError);
    }

    private static void RemoveStaging(string directory)
    {
        if (directory == null)
            return;
        try { Directory.Delete(directory, true); }
        catch (IOException) { }
        catch (UnauthorizedAccessException) { }
    }

    private static string QuoteArgument(string value)
    {
        var result = new StringBuilder("\"");
        int backslashes = 0;
        foreach (char character in value)
        {
            if (character == '\\')
            {
                backslashes++;
                continue;
            }
            result.Append('\\', character == '"' ? backslashes * 2 + 1 : backslashes);
            result.Append(character);
            backslashes = 0;
        }
        return result.Append('\\', backslashes * 2).Append('"').ToString();
    }
}
