using System;
using System.IO;
using System.Security.Cryptography;
using System.Text;
using System.Web.Script.Serialization;
using System.Windows;
using System.Windows.Media;
using System.Windows.Media.Imaging;

namespace Telecode {
    static class Tests {
        static void MustFail(Action action) {
            try { action(); } catch (InvalidDataException) { return; }
            throw new Exception("Unexpected trust");
        }
        [STAThread]
        public static int Main(string[] args) {
            string dist = args[0], root = args[1];
            var item = new JavaScriptSerializer().Deserialize<Release>(File.ReadAllText(Path.Combine(dist, Updates.Manifest)));
            string key = Updates.Resource("publisher");
            if (!item.Check(key, Updates.Repo, "0.0.0") || item.Check(key, Updates.Repo, Updates.Current) ||
                item.Check(key, Updates.Repo, "65535.0.0")) return 2;
            using (var file = File.OpenRead(Path.Combine(dist, Updates.Package))) item.Match(file);
            MustFail(() => item.Check(key, "different/repo", "0.0.0"));
            MustFail(() => item.Match(new MemoryStream(new byte[1])));
            item.Digest = new string('0', 64);
            MustFail(() => item.Check(key, Updates.Repo, "0.0.0"));
            Console.WriteLine("OK signed release, installer, rollback and tampering");
            var demo = new Profile { Name = "exemplo_bot", Project = @"C:\Projetos\Exemplo", Auto = true,
                                     Input = true, Token = "123456:synthetic_secret_only" };
            demo.Save();
            if (Profile.Load().Token != demo.Token ||
                Encoding.UTF8.GetString(File.ReadAllBytes(Path.Combine(Profile.Root,"profile.bin"))).Contains(demo.Token))
                return 3;
            Profile.Forget();
            string hint = Path.Combine(Path.GetDirectoryName(Profile.Root), "desktop-import.bin");
            Directory.CreateDirectory(Path.Combine(Profile.Root,"data"));
            File.WriteAllText(Path.Combine(Profile.Root,"data","access_key.json"), "{}");
            var suggestion = new { Source = Profile.Root, Project = Profile.Root, Scope = "test", Input = true };
            File.WriteAllBytes(hint, ProtectedData.Protect(Encoding.UTF8.GetBytes(
                new JavaScriptSerializer().Serialize(suggestion)), null, DataProtectionScope.CurrentUser));
            if (!Profile.Suggestion().Input) return 5;
            File.Delete(hint);
            Console.WriteLine("OK migration hint");
            Console.WriteLine("OK DPAPI");
            using (var worker = new Worker(demo, "smoke", Path.Combine(root, "PipeProbe"))) {
                if (worker.Read(null).GetAwaiter().GetResult() != "SMOKE") return 4;
            }
            Console.WriteLine("OK local pipe and packaged Python");
            var isolated = Path.Combine(root, "MigrationProbe");
            var legacy = Path.Combine(isolated, "clone ã");
            var data = Path.Combine(legacy, "data");
            var dest = Path.Combine(isolated, "TeleCodeAI", "Windows", "data");
            Directory.CreateDirectory(data);
            Directory.CreateDirectory(dest);
            File.WriteAllText(Path.Combine(data, "access_key.json"), "synthetic");
            var probe = new System.Diagnostics.ProcessStartInfo(
                Path.Combine(AppDomain.CurrentDomain.BaseDirectory, @"runtime\python.exe"),
                "-I -B -X utf8 -c \"from core.windows_import import transfer; from pathlib import Path; " +
                "import os; p=Path(os.environ['LOCALAPPDATA']); " +
                "assert transfer(p/'clone ã'/'data',p/'TeleCodeAI'/'Windows'/'data'," +
                "dict(Name='demo', Project='Projeto ç', Input=True, Migrated=True),b'synthetic')=='IMPORTED'\"") {
                UseShellExecute = false, CreateNoWindow = true, WorkingDirectory = AppDomain.CurrentDomain.BaseDirectory
            };
            probe.EnvironmentVariables["TELECODEAI_INSTALLED"] = "1";
            probe.EnvironmentVariables["LOCALAPPDATA"] = isolated;
            using (var process = System.Diagnostics.Process.Start(probe)) {
                process.WaitForExit();
                if (process.ExitCode != 0) return 6;
            }
            File.Copy(Path.Combine(Path.GetDirectoryName(dest), "profile.bin"), Path.Combine(Profile.Root, "profile.bin"));
            var migrated = Profile.Load();
            if (!migrated.Input || !migrated.Migrated || migrated.Project != "Projeto ç" || Profile.Suggestion() != null)
                return 7;
            Profile.Forget();
            Console.WriteLine("OK embedded Python to Windows DPAPI migration");
            var app = new Application();
            var shell = new Shell(demo);
            var icon = (BitmapSource)shell.Preview("Bot").DataContext;
            if (icon.PixelWidth != 256 || icon.PixelHeight != 256) return 8;
            Console.WriteLine("OK Windows icon");
            shell.TestNavigation();
            var markers = new [] { "🟢 ", "🟠 ", "🔴 ", "⚪ ", "" };
            var expected = new [] { "#FF009161", "#FFE07000", "#FFD22F42", "#FF708090", "#FF708090" };
            for (int i=0; i<markers.Length; i++) {
                var row = Shell.QuotaLine(markers[i] + "Estado");
                var dot = (System.Windows.Shapes.Ellipse)row.Children[0];
                var label = (System.Windows.Controls.TextBlock)row.Children[1];
                if (dot.Fill.ToString() != expected[i] || label.Text != "Estado") return 9;
            }
            Console.WriteLine("OK quota indicator colors and labels");
            foreach (string page in new [] { "Bot", "Pair", "Project", "Home", "Accounts", "Limits", "Topics", "Models", "Charts", "Versions" }) {
                var frame = shell.Preview(page);
                frame.Measure(new Size(834, 571));
                frame.Arrange(new Rect(0,0,834,571));
                frame.UpdateLayout();
                var img = new RenderTargetBitmap(834,571,96,96,PixelFormats.Pbgra32);
                img.Render(frame);
                var png = new PngBitmapEncoder();
                png.Frames.Add(BitmapFrame.Create(img));
                using (var output = File.Create(Path.Combine(root, page + ".png"))) png.Save(output);
            }
            Console.WriteLine("OK WPF navigation and 10 screens");
            return 0;
        }
    }
}
