using Microsoft.Win32;
using System;
using System.Diagnostics;
using System.IO;
using System.Security.Cryptography;
using System.Text;
using System.Threading.Tasks;
using System.Web.Script.Serialization;

namespace Telecode {
    public sealed class Profile {
        public string Token { get; set; }
        public string Name { get; set; }
        public string Project { get; set; }
        public bool Input { get; set; }
        public bool Auto { get; set; }
        public bool Hooks { get; set; }
        public bool Migrated { get; set; }
        public int Protection { get; set; }
        public long PauseUntil { get; set; }
        public bool DiscardPending { get; set; }
        public string Source { get; set; }
        public string Scope { get; set; }

        public static Profile Suggestion() {
            var file = Path.Combine(Path.GetDirectoryName(Root), "desktop-import.bin");
            if (File.Exists(FileName) || !File.Exists(file)) return null;
            try {
                var bytes = ProtectedData.Unprotect(File.ReadAllBytes(file), null, DataProtectionScope.CurrentUser);
                var hint = new JavaScriptSerializer().Deserialize<Profile>(Encoding.UTF8.GetString(bytes));
                if (String.IsNullOrEmpty(hint.Scope) || !Directory.Exists(hint.Source) ||
                    !Directory.Exists(hint.Project)) return null;
                var key = Path.Combine(hint.Source, "data", "access_key.json");
                return File.Exists(key) || (File.Exists(key + ".migrating") &&
                       new FileInfo(key + ".migrating").Length > 40) ? hint : null;
            } catch (Exception) { return null; }
        }

#if TEST
        public static readonly string Root = Path.Combine(AppDomain.CurrentDomain.BaseDirectory, "TestProfile");
#else
        public static readonly string Root = Path.Combine(
            Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "TeleCodeAI", "Windows");
#endif
        static readonly string FileName = Path.Combine(Root, "profile.bin");
        const string Run = @"Software\Microsoft\Windows\CurrentVersion\Run";
        static readonly string Launch = "\"" + System.Reflection.Assembly.GetExecutingAssembly().Location + "\" --tray";

        public static bool Startup {
            get { return (string)Registry.GetValue(@"HKEY_CURRENT_USER\" + Run, "TelecodeAI", null) == Launch; }
            set {
                using (var key = Registry.CurrentUser.CreateSubKey(Run)) {
                    if (value) key.SetValue("TelecodeAI", Launch);
                    else if (Startup) key.DeleteValue("TelecodeAI", false);
                }
            }
        }
        public static Profile Load() {
            if (!File.Exists(FileName)) return new Profile { Auto = true };
            byte[] bytes = ProtectedData.Unprotect(File.ReadAllBytes(FileName), null, DataProtectionScope.CurrentUser);
            return new JavaScriptSerializer().Deserialize<Profile>(Encoding.UTF8.GetString(bytes));
        }
        public void Save() {
            Directory.CreateDirectory(Root);
            byte[] bytes = Encoding.UTF8.GetBytes(new JavaScriptSerializer().Serialize(this));
            byte[] encrypted = ProtectedData.Protect(bytes, null, DataProtectionScope.CurrentUser);
            string temp = FileName + "." + Guid.NewGuid().ToString("N");
            File.WriteAllBytes(temp, encrypted);
            try {
                if (File.Exists(FileName)) File.Replace(temp, FileName, null);
                else File.Move(temp, FileName);
            } finally { if (File.Exists(temp)) File.Delete(temp); }
        }
        public static void Forget() { File.Delete(FileName); }
    }

    sealed class Worker : IDisposable {
        readonly Process process;
        public Worker(Profile config, string action, string testRoot = null, object options = null) {
            string root = AppDomain.CurrentDomain.BaseDirectory;
            var info = new ProcessStartInfo(Path.Combine(root, @"runtime\python.exe"), "-I -B -u -X utf8 bridge.py") {
                UseShellExecute = false, WorkingDirectory = root, CreateNoWindow = true,
                RedirectStandardInput = true, RedirectStandardOutput = true, RedirectStandardError = true,
                StandardOutputEncoding = Encoding.UTF8, StandardErrorEncoding = Encoding.UTF8
            };
            foreach (var name in new [] {"TELEGRAM_BOT_TOKEN", "BOT_CODEX_HOME", "BOT_CODEX_BIN", "PYTHONPATH",
                                         "PYTHONHOME", "OAUTH_PORT", "DEFAULT_PROJECT_DIR", "OPENAI_API_KEY"})
                info.EnvironmentVariables.Remove(name);
            if (testRoot != null) info.EnvironmentVariables["LOCALAPPDATA"] = testRoot;
            info.EnvironmentVariables["TELECODEAI_INSTALLED"] = "1";
            process = Process.Start(info);
            process.BeginErrorReadLine(); // Não persistir dados do transporte.
            Write(new JavaScriptSerializer().Serialize(new {
                options = options, action = action, source = config.Source, scope = config.Scope, token = config.Token, project = config.Project, input = config.Input
            }));
        }
        public void Write(string text) {
            byte[] message = Encoding.UTF8.GetBytes(text + "\n");
            var stream = process.StandardInput.BaseStream;
            stream.Write(message, 0, message.Length);
            stream.Flush();
        }
        public async Task<string> Read(Action<string, Worker> callback) {
            string line, result = "FAILED";
            while ((line = await process.StandardOutput.ReadLineAsync()) != null) {
                if (!line.StartsWith("TC|", StringComparison.Ordinal)) continue;
                result = line.Substring(3);
                if (callback != null) callback(result, this);
            }
            await Task.Run(() => process.WaitForExit());
            return result;
        }
        public static async Task<string> Request(Profile profile, string cmd, Action<string, Worker> callback = null) {
            using (var child = new Worker(profile, cmd)) return await child.Read(callback);
        }
        public void Dispose() {
            process.StandardInput.Close();
            process.Dispose();
        }
    }
}
