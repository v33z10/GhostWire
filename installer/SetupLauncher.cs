using System;
using System.Diagnostics;
using System.IO;
using System.IO.Compression;
using System.Reflection;
using System.Security.AccessControl;
using System.Security.Principal;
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
            using (WindowsIdentity identity = WindowsIdentity.GetCurrent())
            {
                if (!new WindowsPrincipal(identity).IsInRole(WindowsBuiltInRole.Administrator))
                    throw new UnauthorizedAccessException("Windows administrator approval is required to start Setup.");
            }
            directory = CreateStagingDirectory();
            using (Stream payload = Assembly.GetExecutingAssembly().GetManifestResourceStream("GhostWire.Setup.zip"))
            using (var archive = new ZipArchive(payload, ZipArchiveMode.Read))
                archive.ExtractToDirectory(directory);

            var start = new ProcessStartInfo(Path.Combine(directory, "GhostWire-Setup.exe"));
            start.Arguments = string.Join(" ", Array.ConvertAll(args, QuoteArgument));
            start.WorkingDirectory = directory;
            start.UseShellExecute = false;
            start.EnvironmentVariables["PYINSTALLER_RESET_ENVIRONMENT"] = "1";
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

    private static string CreateStagingDirectory()
    {
        string root = Environment.GetFolderPath(Environment.SpecialFolder.CommonApplicationData);
        if (string.IsNullOrWhiteSpace(root) || !Directory.Exists(root))
            throw new IOException("Windows ProgramData could not be located.");

        var admins = new SecurityIdentifier(WellKnownSidType.BuiltinAdministratorsSid, null);
        var system = new SecurityIdentifier(WellKnownSidType.LocalSystemSid, null);
        var security = new DirectorySecurity();
        security.SetOwner(admins);
        security.SetAccessRuleProtection(true, false);
        const InheritanceFlags inherit = InheritanceFlags.ContainerInherit | InheritanceFlags.ObjectInherit;
        security.AddAccessRule(new FileSystemAccessRule(admins, FileSystemRights.FullControl, inherit,
            PropagationFlags.None, AccessControlType.Allow));
        security.AddAccessRule(new FileSystemAccessRule(system, FileSystemRights.FullControl, inherit,
            PropagationFlags.None, AccessControlType.Allow));
        string staging = Path.Combine(root, "GhostWire-Setup-" + Guid.NewGuid().ToString("N"));
        return Directory.CreateDirectory(staging, security).FullName;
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
