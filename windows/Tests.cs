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
            Console.WriteLine("OK DPAPI");
            using (var worker = new Worker(demo, "smoke", Path.Combine(root, "PipeProbe"))) {
                if (worker.Read(null).GetAwaiter().GetResult() != "SMOKE") return 4;
            }
            Console.WriteLine("OK local pipe and packaged Python");
            var app = new Application();
            var shell = new Shell(demo);
            foreach (string page in new [] { "Bot", "Pair", "Project", "Home" }) {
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
            Console.WriteLine("OK WPF 4 screens");
            return 0;
        }
    }
}
