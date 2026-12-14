using System;
using System.IO;
using System.Net;
using System.Net.Http;
using System.Reflection;
using System.Security.Cryptography;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading.Tasks;
using System.Web.Script.Serialization;

namespace Telecode {
    public sealed class Release {
        public string Version { get; set; }
        public string Digest { get; set; }
        public long Length { get; set; }
        public string Signature { get; set; }

        public byte[] Statement(string repo) {
            if (!Regex.IsMatch(Version, @"\A(0|[1-9]\d{0,4})\.(0|[1-9]\d{0,4})\.(0|[1-9]\d{0,4})\z")
                || !Regex.IsMatch(Digest, @"\A[A-F0-9]{64}\z") || Length < 1 || Length > 150000000)
                throw new InvalidDataException();
            return Encoding.UTF8.GetBytes("TelecodeAI.Windows/v1\n" + repo + "\n" + Version + "\n"
                + Length.ToString(System.Globalization.CultureInfo.InvariantCulture) + "\n" + Digest);
        }

        public static string Hash(Stream input) {
            using (var sha = SHA256.Create())
                return BitConverter.ToString(sha.ComputeHash(input)).Replace("-", "");
        }

        public bool Check(string key, string repo, string current) {
            using (var rsa = new RSACryptoServiceProvider(new CspParameters(24) { Flags = CspProviderFlags.CreateEphemeralKey })) {
                rsa.PersistKeyInCsp = false;
                rsa.FromXmlString(key);
                if (rsa.KeySize < 3072 || !rsa.VerifyData(Statement(repo), "SHA256", Convert.FromBase64String(Signature)))
                    throw new InvalidDataException("Assinatura inválida.");
            }
            return new Version(Version) > new Version(current);
        }

        public void Match(Stream stream) {
            if (stream.Length != Length || Digest != Hash(stream))
                throw new InvalidDataException("Pacote divergente.");
        }
    }

#if PUBLISH
    static class Publisher {
        static int Main(string[] args) {
            var path = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
                                    "TelecodeAI", "Publisher", "release.key");
            using (var rsa = new RSACryptoServiceProvider(3072, new CspParameters(24) { Flags = CspProviderFlags.CreateEphemeralKey })) {
                rsa.PersistKeyInCsp = false;
                if (args[0] == "create") {
                    Directory.CreateDirectory(Path.GetDirectoryName(path));
                    var blob = ProtectedData.Protect(rsa.ExportCspBlob(true), null, DataProtectionScope.CurrentUser);
                    using (var output = new FileStream(path, FileMode.CreateNew, FileAccess.Write))
                        output.Write(blob, 0, blob.Length);
                }
                rsa.ImportCspBlob(ProtectedData.Unprotect(File.ReadAllBytes(path), null, DataProtectionScope.CurrentUser));
                var pub = rsa.ToXmlString(false);
                if (args[0] == "sign") {
                    var manifest = new Release { Version = args[2] };
                    using (var file = File.OpenRead(args[3])) {
                        manifest.Length = file.Length;
                        manifest.Digest = Release.Hash(file);
                    }
                    manifest.Signature = Convert.ToBase64String(rsa.SignData(manifest.Statement(args[1]), "SHA256"));
                    if (!manifest.Check(pub, args[1], "0.0.0")) return 2;
                    File.WriteAllText(args[4], new JavaScriptSerializer().Serialize(manifest), new UTF8Encoding(false));
                } else {
                    File.WriteAllText(args[1], pub);
                }
            }
            return 0;
        }
    }
#else
    static class Updates {
        public const string Package = "TelecodeAI-Setup.exe";
        public const string Manifest = "TelecodeAI-Update.json";
        public static readonly string Current = Assembly.GetExecutingAssembly().GetName().Version.ToString(3);
        public static readonly string Repo = Resource("repository").Trim();
        public static string Resource(string key) {
            using (var reader = new StreamReader(Assembly.GetExecutingAssembly().GetManifestResourceStream(key)))
                return reader.ReadToEnd();
        }

        static async Task<byte[]> Download(string asset, long limit) {
            var url = new Uri("https://github.com/" + Repo + "/releases/latest/download/" + asset);
            using (var client = new HttpClient(new HttpClientHandler { AllowAutoRedirect = false, UseCookies = false })) {
                client.Timeout = TimeSpan.FromSeconds(70);
                client.DefaultRequestHeaders.UserAgent.ParseAdd("TelecodeAI/" + Current);
                using (var deadline = new System.Threading.CancellationTokenSource(TimeSpan.FromSeconds(90))) {
                    for (int n = 0; n < 5; n++) {
                        if (url.Scheme != "https" || !url.IsDefaultPort || url.UserInfo.Length != 0 ||
                            !(url.Host == "github.com" || url.Host.EndsWith(".githubusercontent.com", StringComparison.OrdinalIgnoreCase)))
                            throw new InvalidDataException();
                        using (var res = await client.GetAsync(url, HttpCompletionOption.ResponseHeadersRead, deadline.Token)) {
                            if ((int)res.StatusCode / 100 == 3 && res.Headers.Location != null) {
                                url = new Uri(url, res.Headers.Location);
                                continue;
                            }
                            if (asset == Manifest && res.StatusCode == HttpStatusCode.NotFound) return null;
                            res.EnsureSuccessStatusCode();
                            if (res.Content.Headers.ContentLength > limit) throw new InvalidDataException();
                            using (var data = new MemoryStream())
                            using (var stream = await res.Content.ReadAsStreamAsync()) {
                                int count;
                                byte[] bytes = new byte[65536];
                                while ((count = await stream.ReadAsync(bytes, 0, bytes.Length, deadline.Token)) > 0) {
                                    if (data.Length + count > limit) throw new InvalidDataException();
                                    data.Write(bytes, 0, count);
                                }
                                return data.ToArray();
                            }
                        }
                    }
                }
            }
            throw new InvalidDataException();
        }

        public static async Task<Release> Check() {
            var raw = await Download(Manifest, 16384);
            if (raw == null) throw new FileNotFoundException();
            var item = new JavaScriptSerializer().Deserialize<Release>(Encoding.UTF8.GetString(raw));
            return item.Check(Resource("publisher"), Repo, Current) ? item : null;
        }

        public static async Task<string> Stage(Release item, string folder) {
            var bytes = await Download(Package, item.Length);
            using (var stream = new MemoryStream(bytes)) item.Match(stream);
            Directory.CreateDirectory(folder);
            string name = Path.Combine(folder, item.Digest + ".exe");
            if (!File.Exists(name)) {
                using (var target = new FileStream(name, FileMode.CreateNew, FileAccess.Write, FileShare.None))
                    target.Write(bytes, 0, bytes.Length);
            }
            using (var input = File.OpenRead(name)) item.Match(input);
            return name;
        }
    }
#endif
}
