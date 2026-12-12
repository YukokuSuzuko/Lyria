using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.IO.Compression;
using System.Linq;
using System.Net;
using System.Runtime.InteropServices;
using System.Security.Cryptography;
using System.Security.Principal;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading;
using System.Threading.Tasks;
using System.Web.Script.Serialization;
using System.Windows.Forms;
using Microsoft.Win32;

[assembly: System.Reflection.AssemblyProduct("Lyria STUDIO")]
#if PATCH_FROM_064
[assembly: System.Reflection.AssemblyTitle("Lyria v0.7.3 离线增量更新器（支持 v0.6.4 / v0.7.x）")]
#else
[assembly: System.Reflection.AssemblyTitle("Lyria STUDIO 原地增量更新器")]
#endif
[assembly: System.Reflection.AssemblyVersion("0.7.3.0")]
[assembly: System.Reflection.AssemblyFileVersion("0.7.3.0")]
[assembly: System.Reflection.AssemblyInformationalVersion("v0.7.3 测试版")]

namespace LyriaUpdater {
    internal sealed class ManifestEntry {
        public string Path;
        public string Group;
        public long Bytes;
        public string Sha256;
    }

    internal sealed class UpdateManifest {
        public int Schema;
        public string Version;
        public string DisplayVersion;
        public string EntryExe;
        public string UpdaterExe;
        public string AppAsset;
        public string AppSha256;
        public long AppBytes;
        public string RuntimeAsset;
        public string RuntimeSha256;
        public long RuntimeBytes;
        public string RuntimePinSha256;
        public string DirectMlPinSha256;
        public Dictionary<string, ManifestEntry> Files = new Dictionary<string, ManifestEntry>(StringComparer.OrdinalIgnoreCase);
    }

    internal sealed class Options {
        public string Mode = "in-app";
        public string InstallRoot;
        public int WaitPid;
        public string ManifestUrl;
        public string ManifestSha256;
        public string AppUrl;
        public string AppSha256;
        public string RuntimeUrl;
        public string RuntimeSha256;
        public string ManifestPath;
        public string AppZipPath;
        public string RuntimeZipPath;
        public string RestartExe;
        public string RegistrySubkey;
        public string PatchDir;
        public bool Silent;
        public bool Elevated;
    }

    internal static class UpdateCore {
        private static readonly Regex ShaRe = new Regex("^[0-9a-f]{64}$", RegexOptions.Compiled | RegexOptions.CultureInvariant);
        private static readonly Regex GitHubInitialUrlRe = new Regex(
            @"^https://github\.com/YukokuSuzuko/Lyria/releases/download/[A-Za-z0-9._-]+/[A-Za-z0-9._-]+$",
            RegexOptions.Compiled | RegexOptions.CultureInvariant | RegexOptions.IgnoreCase);
        private static readonly string[] DomesticMirrorPrefixes = new[] { "https://gh-proxy.com/", "https://ghfast.top/" };
        private static readonly byte[] PatchMagic = new byte[] {
            (byte)'L',(byte)'Y',(byte)'R',(byte)'I',(byte)'A',(byte)'0',(byte)'7',(byte)'0',
            (byte)'P',(byte)'A',(byte)'T',(byte)'C',(byte)'H', 0, 0, 0
        };

        public static string NormalizeCleanVersion(string raw) {
            if (string.IsNullOrWhiteSpace(raw)) return "0.7.3";
            string s = raw.Trim();
            if (s.StartsWith("v", StringComparison.OrdinalIgnoreCase)) s = s.Substring(1);
            int sp = s.IndexOf(' ');
            if (sp > 0) s = s.Substring(0, sp);
            return s;
        }

        public static void AssertNotMuseumArchive(string installRoot) {
            string cur = installRoot;
            while (!string.IsNullOrEmpty(cur)) {
                if (File.Exists(Path.Combine(cur, "LYRIA_MUSEUM_ARCHIVE.json"))
                    || File.Exists(Path.Combine(cur, @"evidence\archive-receipt.json"))) {
                    throw new InvalidOperationException("检测到馆藏只读归档目录（LYRIA_MUSEUM_ARCHIVE.json），禁止在馆藏内执行原地更新。请先复制到独立目录后再更新。");
                }
                string parent = Path.GetDirectoryName(cur);
                if (string.Equals(parent, cur, StringComparison.OrdinalIgnoreCase)) break;
                cur = parent;
            }
        }

        public static string Sha256File(string path) {
            using (var fs = new FileStream(path, FileMode.Open, FileAccess.Read, FileShare.Read))
            using (var sha = SHA256.Create()) {
                byte[] hash = sha.ComputeHash(fs);
                return BitConverter.ToString(hash).Replace("-", "").ToLowerInvariant();
            }
        }

        public static string Sha256Bytes(byte[] data) {
            using (var sha = SHA256.Create()) {
                byte[] hash = sha.ComputeHash(data);
                return BitConverter.ToString(hash).Replace("-", "").ToLowerInvariant();
            }
        }

        public static UpdateManifest ParseManifest(string jsonText) {
            var js = new JavaScriptSerializer { MaxJsonLength = 64 * 1024 * 1024 };
            var doc = js.Deserialize<Dictionary<string, object>>(jsonText);
            if (doc == null) throw new InvalidDataException("更新清单格式无效。");

            var m = new UpdateManifest();
            m.Schema = doc.ContainsKey("schema") ? Convert.ToInt32(doc["schema"]) : 0;
            if (m.Schema != 1) throw new InvalidDataException("不支持的更新清单版本。");

            m.Version = (doc.ContainsKey("version") ? Convert.ToString(doc["version"]) : "") ?? "";
            m.DisplayVersion = (doc.ContainsKey("display_version") ? Convert.ToString(doc["display_version"]) : m.Version) ?? m.Version;
            if (string.IsNullOrWhiteSpace(m.Version)) throw new InvalidDataException("更新清单缺少版本号。");

            m.EntryExe = Fs.Relative(doc.ContainsKey("entry_exe") ? Convert.ToString(doc["entry_exe"]) : "app/Lyria.exe");
            m.UpdaterExe = doc.ContainsKey("updater_exe") && doc["updater_exe"] != null
                ? Fs.Relative(Convert.ToString(doc["updater_exe"])) : "";

            var pkgs = doc.ContainsKey("packages") ? doc["packages"] as Dictionary<string, object> : null;
            if (pkgs != null) {
                var appPkg = pkgs.ContainsKey("app") ? pkgs["app"] as Dictionary<string, object> : null;
                if (appPkg != null) {
                    m.AppAsset = Convert.ToString(appPkg.ContainsKey("asset") ? appPkg["asset"] : "app.zip");
                    m.AppSha256 = (Convert.ToString(appPkg.ContainsKey("sha256") ? appPkg["sha256"] : "") ?? "").ToLowerInvariant();
                    m.AppBytes = appPkg.ContainsKey("bytes") ? Convert.ToInt64(appPkg["bytes"]) : 0;
                }
                var rtPkg = pkgs.ContainsKey("runtime") ? pkgs["runtime"] as Dictionary<string, object> : null;
                if (rtPkg != null) {
                    m.RuntimeAsset = Convert.ToString(rtPkg.ContainsKey("asset") ? rtPkg["asset"] : "runtime.zip");
                    m.RuntimeSha256 = (Convert.ToString(rtPkg.ContainsKey("sha256") ? rtPkg["sha256"] : "") ?? "").ToLowerInvariant();
                    m.RuntimeBytes = rtPkg.ContainsKey("bytes") ? Convert.ToInt64(rtPkg["bytes"]) : 0;
                    m.RuntimePinSha256 = (Convert.ToString(rtPkg.ContainsKey("runtime_pin_sha256") ? rtPkg["runtime_pin_sha256"] : "") ?? "").ToLowerInvariant();
                    m.DirectMlPinSha256 = (Convert.ToString(rtPkg.ContainsKey("directml_pin_sha256") ? rtPkg["directml_pin_sha256"] : "") ?? "").ToLowerInvariant();
                }
            }

            var listObj = doc.ContainsKey("files") ? doc["files"] as System.Collections.ArrayList : null;
            if (listObj == null || listObj.Count == 0) throw new InvalidDataException("更新清单文件列表为空。");
            foreach (object itemObj in listObj) {
                var row = itemObj as Dictionary<string, object>;
                if (row == null) throw new InvalidDataException("更新清单条目无效。");
                string rel = Fs.Relative(Convert.ToString(row["path"]));
                if (rel.Equals("manifest.json", StringComparison.OrdinalIgnoreCase)) continue;
                string grp = row.ContainsKey("group") && row["group"] != null ? Convert.ToString(row["group"]) : "app";
                if (grp != "app" && grp != "runtime") throw new InvalidDataException("未知更新分组：" + grp);
                long bytes = Convert.ToInt64(row["bytes"]);
                string sha = (Convert.ToString(row["sha256"]) ?? "").ToLowerInvariant();
                if (bytes < 0 || !ShaRe.IsMatch(sha)) throw new InvalidDataException("文件校验字段无效：" + rel);
                if (m.Files.ContainsKey(rel)) throw new InvalidDataException("更新清单包含重复路径：" + rel);
                m.Files[rel] = new ManifestEntry { Path = rel, Group = grp, Bytes = bytes, Sha256 = sha };
            }
            return m;
        }

        public static HashSet<string> ReadOldManagedFiles(string installRoot) {
            var result = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
            using (var pins = new Pins()) {
                pins.Hold(installRoot);
                string newMf = Path.Combine(installRoot, "manifest.json");
                if (pins.HasFile(newMf)) {
                    try {
                        var js = new JavaScriptSerializer { MaxJsonLength = 64 * 1024 * 1024 };
                        string text;
                        using (var fs = pins.Read(newMf))
                        using (var sr = new StreamReader(fs, Encoding.UTF8)) text = sr.ReadToEnd();
                        var doc = js.Deserialize<Dictionary<string, object>>(text);
                        var rows = doc != null && doc.ContainsKey("files") ? doc["files"] as System.Collections.ArrayList : null;
                        if (rows != null) {
                            foreach (object rObj in rows) {
                                var row = rObj as Dictionary<string, object>;
                                if (row != null && row.ContainsKey("path")) {
                                    try { result.Add(Fs.Relative(Convert.ToString(row["path"]))); } catch { }
                                }
                            }
                        }
                    } catch { }
                }
                string oldMf = Path.Combine(installRoot, "base-files.json");
                if (pins.HasFile(oldMf)) {
                    result.Add("base-files.json");
                    try {
                        var js = new JavaScriptSerializer { MaxJsonLength = 64 * 1024 * 1024 };
                        string text;
                        using (var fs = pins.Read(oldMf))
                        using (var sr = new StreamReader(fs, Encoding.UTF8)) text = sr.ReadToEnd();
                        var doc = js.Deserialize<Dictionary<string, object>>(text);
                        var rows = doc != null && doc.ContainsKey("files") ? doc["files"] as System.Collections.ArrayList : null;
                        if (rows != null) {
                            foreach (object rObj in rows) {
                                var row = rObj as Dictionary<string, object>;
                                if (row != null && row.ContainsKey("path")) {
                                    try { result.Add(Fs.Relative(Convert.ToString(row["path"]))); } catch { }
                                }
                            }
                        }
                    } catch { }
                }
            }
            return result;
        }

        public static Dictionary<string, string> ReadInstalledFileDigests(string installRoot) {
            var digests = new Dictionary<string, string>(StringComparer.OrdinalIgnoreCase);
            using (var pins = new Pins()) {
                pins.Hold(installRoot);
                string newMf = Path.Combine(installRoot, "manifest.json");
                if (!pins.HasFile(newMf)) return digests;
                try {
                    var js = new JavaScriptSerializer { MaxJsonLength = 64 * 1024 * 1024 };
                    string text;
                    using (var fs = pins.Read(newMf))
                    using (var sr = new StreamReader(fs, Encoding.UTF8)) text = sr.ReadToEnd();
                    var doc = js.Deserialize<Dictionary<string, object>>(text);
                    var rows = doc != null && doc.ContainsKey("files") ? doc["files"] as System.Collections.ArrayList : null;
                    if (rows != null) {
                        foreach (object rObj in rows) {
                            var row = rObj as Dictionary<string, object>;
                            if (row != null && row.ContainsKey("path") && row.ContainsKey("sha256")) {
                                try {
                                    string rel = Fs.Relative(Convert.ToString(row["path"]));
                                    string sha = (Convert.ToString(row["sha256"]) ?? "").ToLowerInvariant();
                                    if (ShaRe.IsMatch(sha)) digests[rel] = sha;
                                } catch { }
                            }
                        }
                    }
                } catch { }
            }
            return digests;
        }

        public static bool IsRuntimeUpToDate(string installRoot, UpdateManifest manifest, bool allowLegacy064 = false, Action<int, string> progress = null) {
            var runtimeFiles = manifest.Files.Values.Where(f => f.Group == "runtime").ToList();
            if (runtimeFiles.Count == 0) return true;
            try {
                Dictionary<string, string> installedDigests = ReadInstalledFileDigests(installRoot);
                using (var pins = new Pins()) {
                    pins.Hold(installRoot);
                    if (!string.IsNullOrEmpty(manifest.RuntimePinSha256)) {
                        string rtManifest = Path.Combine(installRoot, @"shared-runtime\lyria-shared-runtime.json");
                        if (!pins.HasFile(rtManifest) || Sha256File(rtManifest) != manifest.RuntimePinSha256) return false;
                    }
                    if (!string.IsNullOrEmpty(manifest.DirectMlPinSha256)) {
                        string dmlManifest = Path.Combine(installRoot, @"accelerators\directml\manifest.json");
                        if (!pins.HasFile(dmlManifest) || Sha256File(dmlManifest) != manifest.DirectMlPinSha256) return false;
                    }
                    int total = runtimeFiles.Count;
                    int idx = 0;
                    foreach (var item in runtimeFiles) {
                        idx++;
                        string full = Path.Combine(installRoot, item.Path.Replace('/', '\\'));
                        if (pins.HasFile(full)) {
                            if (new FileInfo(full).Length != item.Bytes) return false;
                            string prevSha;
                            if (installedDigests.TryGetValue(item.Path, out prevSha)
                                && !string.Equals(prevSha, item.Sha256, StringComparison.OrdinalIgnoreCase)) {
                                return false;
                            }
                            if (!string.Equals(Sha256File(full), item.Sha256, StringComparison.OrdinalIgnoreCase)) {
                                return false;
                            }
                            if (progress != null && (idx % 400 == 0 || idx == total)) {
                                progress(36 + (int)(10.0 * idx / Math.Max(1, total)),
                                    string.Format("正在实盘校验本地共享运行库 ({0}/{1})…", idx, total));
                            }
                            continue;
                        }
                        if (allowLegacy064 && item.Path.StartsWith("app/", StringComparison.OrdinalIgnoreCase)) {
                            string legacyFull = Path.Combine(installRoot, ("v0.6.4/" + item.Path.Substring(4)).Replace('/', '\\'));
                            if (pins.HasFile(legacyFull)
                                && new FileInfo(legacyFull).Length == item.Bytes
                                && string.Equals(Sha256File(legacyFull), item.Sha256, StringComparison.OrdinalIgnoreCase)) {
                                continue;
                            }
                        }
                        return false;
                    }
                }
                return true;
            } catch {
                return false;
            }
        }

        public static bool IsAdministrator() {
            using (var id = WindowsIdentity.GetCurrent()) {
                return new WindowsPrincipal(id).IsInRole(WindowsBuiltInRole.Administrator);
            }
        }

        public static bool CanWriteDirectory(string dir) {
            Directory.CreateDirectory(dir);
            string probe = Path.Combine(dir, ".lyria-perm-" + Guid.NewGuid().ToString("N").Substring(0, 12));
            using (var fs = new FileStream(probe, FileMode.CreateNew, FileAccess.Write, FileShare.None)) {
                fs.WriteByte(1);
            }
            File.Delete(probe);
            return true;
        }

        public static void WaitForProcessExit(int pid, Action<int, string> progress) {
            if (pid <= 0) return;
            progress(2, "正在等待 Lyria 主程序退出…");
            try {
                using (var p = Process.GetProcessById(pid)) {
                    if (!p.HasExited) {
                        if (!p.WaitForExit(30000)) {
                            throw new IOException("等待原 Lyria 进程关闭超时，请手动关闭后重试更新。");
                        }
                    }
                }
            } catch (ArgumentException) {
                // Process already exited.
            }
        }

        private static bool IsAllowedRedirectHost(Uri uri, bool allowMirrorHost) {
            if (uri.Scheme != Uri.UriSchemeHttps) return false;
            string host = uri.Host.ToLowerInvariant();
            if (host == "github.com" || host.EndsWith(".github.com") || host.EndsWith(".githubusercontent.com")) {
                return true;
            }
            if (allowMirrorHost) {
                return host == "gh-proxy.com" || host.EndsWith(".gh-proxy.com")
                    || host == "ghfast.top" || host.EndsWith(".ghfast.top");
            }
            return false;
        }

        private static void DownloadSingleCandidate(
            string candidateUrl,
            bool allowMirrorHost,
            string destination,
            Action<int, string> progress,
            int pctStart,
            int pctEnd,
            string label)
        {
            string currentUrl = candidateUrl;
            bool forceDirect = false;
            for (int hop = 0; hop < 8; hop++) {
                HttpWebResponse resp = null;
                try {
                    var req = (HttpWebRequest)WebRequest.Create(currentUrl);
                    req.Method = "GET";
                    req.AllowAutoRedirect = false;
                    req.Timeout = 20000;
                    req.ReadWriteTimeout = 30000;
                    req.UserAgent = "Lyria-STUDIO-Updater/0.7.3";
                    if (forceDirect) {
                        req.Proxy = null;
                    } else {
                        IWebProxy proxy = WebRequest.DefaultWebProxy;
                        if (proxy != null) {
                            proxy.Credentials = CredentialCache.DefaultCredentials;
                            req.Proxy = proxy;
                        }
                    }
                    resp = (HttpWebResponse)req.GetResponse();
                } catch (WebException) {
                    if (!forceDirect && WebRequest.DefaultWebProxy != null) {
                        forceDirect = true;
                        var directReq = (HttpWebRequest)WebRequest.Create(currentUrl);
                        directReq.Method = "GET";
                        directReq.AllowAutoRedirect = false;
                        directReq.Timeout = 20000;
                        directReq.ReadWriteTimeout = 30000;
                        directReq.UserAgent = "Lyria-STUDIO-Updater/0.7.3";
                        directReq.Proxy = null;
                        resp = (HttpWebResponse)directReq.GetResponse();
                    } else {
                        throw;
                    }
                }
                using (resp) {
                    int code = (int)resp.StatusCode;
                    if (code >= 300 && code < 400) {
                        string loc = resp.Headers["Location"];
                        if (string.IsNullOrWhiteSpace(loc)) throw new IOException("更新重定向地址为空。");
                        Uri nextUri = new Uri(new Uri(currentUrl), loc);
                        if (!IsAllowedRedirectHost(nextUri, allowMirrorHost)) {
                            throw new InvalidDataException("禁止重定向至非官方域名：" + nextUri.Host);
                        }
                        currentUrl = nextUri.AbsoluteUri;
                        continue;
                    }
                    if (code != 200) throw new IOException(string.Format("下载 {0} 失败：HTTP {1}", label, code));

                    long total = resp.ContentLength;
                    long received = 0;
                    byte[] buf = new byte[128 * 1024];
                    using (var net = resp.GetResponseStream())
                    using (var dst = new FileStream(destination, FileMode.Create, FileAccess.Write, FileShare.None)) {
                        int n;
                        while ((n = net.Read(buf, 0, buf.Length)) > 0) {
                            dst.Write(buf, 0, n);
                            received += n;
                            if (total > 0) {
                                int pct = pctStart + (int)((pctEnd - pctStart) * Math.Min(1.0, (double)received / total));
                                progress(pct, string.Format("正在下载 {0} ({1:0.0} / {2:0.0} MB)…", label, received / 1048576.0, total / 1048576.0));
                            } else {
                                progress(pctStart, string.Format("正在下载 {0} ({1:0.0} MB)…", label, received / 1048576.0));
                            }
                        }
                    }
                    return;
                }
            }
            throw new IOException("下载重定向次数过多：" + label);
        }

        public static void DownloadWithSystemProxy(string url, string destination, Action<int, string> progress, int pctStart, int pctEnd, string label, string expectedSha256 = null) {
            if (!GitHubInitialUrlRe.IsMatch(url ?? "")) {
                throw new InvalidDataException("拒绝从非官方来源下载更新：" + url);
            }
            try {
                ServicePointManager.SecurityProtocol = SecurityProtocolType.Tls12 | (SecurityProtocolType)12288;
            } catch {
                ServicePointManager.SecurityProtocol = SecurityProtocolType.Tls12;
            }

            string cleanSha = (expectedSha256 ?? "").Trim().ToLowerInvariant();
            bool hasPinnedSha = !string.IsNullOrEmpty(cleanSha) && ShaRe.IsMatch(cleanSha);

            var candidates = new List<KeyValuePair<string, bool>>();
            candidates.Add(new KeyValuePair<string, bool>(url, false));
            if (hasPinnedSha) {
                foreach (string prefix in DomesticMirrorPrefixes) {
                    candidates.Add(new KeyValuePair<string, bool>(prefix + url, true));
                }
            }

            Exception lastError = null;
            for (int idx = 0; idx < candidates.Count; idx++) {
                var item = candidates[idx];
                if (idx > 0) {
                    progress(pctStart, string.Format("官方源连接受阻，正通过国内加速镜像下载 {0}…", label));
                }
                try {
                    DownloadSingleCandidate(item.Key, item.Value, destination, progress, pctStart, pctEnd, label);
                    if (hasPinnedSha) {
                        string actualSha = Sha256File(destination);
                        if (!string.Equals(actualSha, cleanSha, StringComparison.OrdinalIgnoreCase)) {
                            try { if (File.Exists(destination)) File.Delete(destination); } catch { }
                            throw new InvalidDataException(string.Format("{0} SHA-256 校验失败（已丢弃损坏文件）。", label));
                        }
                    }
                    return;
                } catch (Exception ex) {
                    lastError = ex;
                    try { if (File.Exists(destination)) File.Delete(destination); } catch { }
                }
            }
            if (lastError != null) throw lastError;
            throw new IOException("无法下载更新组件：" + label);
        }

        private static void EnsureParentDirs(string root, string relPath, List<string> createdDirs, HashSet<string> existingOrCreated) {
            string dir = Path.GetDirectoryName(Path.Combine(root, relPath.Replace('/', '\\')));
            var toCreate = new Stack<string>();
            while (!string.IsNullOrEmpty(dir) && !dir.Equals(root, StringComparison.OrdinalIgnoreCase)) {
                if (existingOrCreated.Contains(dir) || Fs.Attributes(dir).HasValue) break;
                toCreate.Push(dir);
                dir = Path.GetDirectoryName(dir);
            }
            while (toCreate.Count > 0) {
                string d = toCreate.Pop();
                Fs.NewDirectory(d);
                existingOrCreated.Add(d);
                createdDirs.Add(d);
            }
        }

        public static void ApplyInPlace(
            string rawInstallRoot,
            UpdateManifest manifest,
            string manifestJsonText,
            string appZipPath,
            string runtimeZipPath,
            string registrySubkey,
            Action<int, string> progress,
            CancellationToken stop)
        {
            string installRoot = Fs.Local(rawInstallRoot);
            AssertNotMuseumArchive(installRoot);
            string installFull = installRoot.TrimEnd('\\') + "\\";

            using (var rootPins = new Pins()) {
                rootPins.Hold(installRoot);
            }

            if (!string.IsNullOrEmpty(manifest.AppSha256)) {
                string got = Sha256File(appZipPath);
                if (!string.Equals(got, manifest.AppSha256, StringComparison.OrdinalIgnoreCase)) {
                    throw new InvalidDataException("app.zip SHA-256 校验失败，已中止更新。");
                }
            }
            if (!string.IsNullOrEmpty(runtimeZipPath) && !string.IsNullOrEmpty(manifest.RuntimeSha256)) {
                string got = Sha256File(runtimeZipPath);
                if (!string.Equals(got, manifest.RuntimeSha256, StringComparison.OrdinalIgnoreCase)) {
                    throw new InvalidDataException("runtime.zip SHA-256 校验失败，已中止更新。");
                }
            }

            HashSet<string> oldManaged = ReadOldManagedFiles(installRoot);
            var stagedFiles = new Dictionary<string, string>(StringComparer.OrdinalIgnoreCase);

            string runId = Guid.NewGuid().ToString("N").Substring(0, 12);
            string stageDir = Path.Combine(installRoot, ".lyria-update-stage-" + runId);
            string backupDir = Path.Combine(installRoot, ".lyria-update-backup-" + runId);
            bool preserveBackupOnFailure = false;

            try {
                Fs.NewDirectory(stageDir);
                progress(48, "正在解压并逐文件校验更新内容…");

                Action<string, string> unpackGroup = (zipPath, groupName) => {
                    var expectedGroup = new HashSet<string>(
                        manifest.Files.Values.Where(f => f.Group == groupName).Select(f => f.Path),
                        StringComparer.OrdinalIgnoreCase);
                    if (expectedGroup.Count == 0) return;

                    using (var za = ZipFile.OpenRead(zipPath)) {
                        int count = za.Entries.Count;
                        int idx = 0;
                        foreach (var entry in za.Entries) {
                            stop.ThrowIfCancellationRequested();
                            idx++;
                            if (string.IsNullOrEmpty(entry.Name)) continue;
                            string rel = Fs.Relative(entry.FullName);
                            ManifestEntry meta;
                            if (!manifest.Files.TryGetValue(rel, out meta) || meta.Group != groupName) {
                                throw new InvalidDataException("更新包包含清单外或分组不匹配的文件：" + rel);
                            }
                            string outPath = Path.GetFullPath(Path.Combine(stageDir, rel.Replace('/', '\\')));
                            if (!outPath.StartsWith(stageDir + "\\", StringComparison.OrdinalIgnoreCase)) {
                                throw new InvalidDataException("更新路径越界：" + rel);
                            }
                            Directory.CreateDirectory(Path.GetDirectoryName(outPath));
                            entry.ExtractToFile(outPath, true);
                            var fi = new FileInfo(outPath);
                            if (fi.Length != meta.Bytes || !string.Equals(Sha256File(outPath), meta.Sha256, StringComparison.OrdinalIgnoreCase)) {
                                throw new InvalidDataException("更新文件校验失败：" + rel);
                            }
                            stagedFiles[rel] = outPath;
                            if (idx % 200 == 0 || idx == count) {
                                int pct = groupName == "app"
                                    ? 50 + (int)(20.0 * idx / Math.Max(1, count))
                                    : 70 + (int)(10.0 * idx / Math.Max(1, count));
                                progress(pct, string.Format("正在校验 {0} 组件 ({1}/{2})…", groupName, idx, count));
                            }
                        }
                    }
                    foreach (string reqPath in expectedGroup) {
                        if (!stagedFiles.ContainsKey(reqPath)) {
                            throw new InvalidDataException("更新包缺少清单声明的文件：" + reqPath);
                        }
                    }
                };

                unpackGroup(appZipPath, "app");
                if (!string.IsNullOrEmpty(runtimeZipPath)) {
                    unpackGroup(runtimeZipPath, "runtime");
                } else {
                    var rtItems = manifest.Files.Values.Where(f => f.Group == "runtime").ToList();
                    int rtTotal = rtItems.Count;
                    int rtIdx = 0;
                    using (var rtPins = new Pins()) {
                        rtPins.Hold(installRoot);
                        foreach (var meta in rtItems) {
                            stop.ThrowIfCancellationRequested();
                            rtIdx++;
                            string existing = Path.GetFullPath(Path.Combine(installRoot, meta.Path.Replace('/', '\\')));
                            uint? exAttr = Fs.Attributes(existing);
                            if (exAttr.HasValue && (exAttr.Value & 0x410) == 0
                                && new FileInfo(existing).Length == meta.Bytes
                                && string.Equals(Sha256File(existing), meta.Sha256, StringComparison.OrdinalIgnoreCase)) {
                                if (rtIdx % 400 == 0 || rtIdx == rtTotal) {
                                    progress(70 + (int)(10.0 * rtIdx / Math.Max(1, rtTotal)),
                                        string.Format("正在核验复用本地运行库 ({0}/{1})…", rtIdx, rtTotal));
                                }
                                continue;
                            }
                            if (meta.Path.StartsWith("app/", StringComparison.OrdinalIgnoreCase)) {
                                string legacyRel = "v0.6.4/" + meta.Path.Substring(4);
                                string legacyPath = Path.GetFullPath(Path.Combine(installRoot, legacyRel.Replace('/', '\\')));
                                uint? lgAttr = Fs.Attributes(legacyPath);
                                if (lgAttr.HasValue && (lgAttr.Value & 0x410) == 0
                                    && new FileInfo(legacyPath).Length == meta.Bytes
                                    && string.Equals(Sha256File(legacyPath), meta.Sha256, StringComparison.OrdinalIgnoreCase)) {
                                    string outPath = Path.GetFullPath(Path.Combine(stageDir, meta.Path.Replace('/', '\\')));
                                    if (!outPath.StartsWith(stageDir + "\\", StringComparison.OrdinalIgnoreCase)) {
                                        throw new InvalidDataException("更新路径越界：" + meta.Path);
                                    }
                                    Directory.CreateDirectory(Path.GetDirectoryName(outPath));
                                    using (var srcFs = rtPins.Read(legacyPath))
                                    using (var dstFs = new FileStream(outPath, FileMode.Create, FileAccess.Write, FileShare.None)) {
                                        srcFs.CopyTo(dstFs);
                                    }
                                    stagedFiles[meta.Path] = outPath;
                                    if (rtIdx % 250 == 0 || rtIdx == rtTotal) {
                                        progress(70 + (int)(10.0 * rtIdx / Math.Max(1, rtTotal)),
                                            string.Format("正在校验复用本地运行库 ({0}/{1})…", rtIdx, rtTotal));
                                    }
                                    continue;
                                }
                            }
                            throw new InvalidDataException("本地缺少所需运行库组件，请下载完整安装包进行升级：" + meta.Path);
                        }
                    }
                }

                string stagedManifest = Path.Combine(stageDir, "manifest.json");
                File.WriteAllText(stagedManifest, manifestJsonText, new UTF8Encoding(false));

                // Prepare retired files and target replacement list.
                var toBackupRel = new HashSet<string>(stagedFiles.Keys, StringComparer.OrdinalIgnoreCase);
                var retiredFiles = new List<string>();
                foreach (string oldRel in oldManaged) {
                    if (!manifest.Files.ContainsKey(oldRel)) {
                        toBackupRel.Add(oldRel);
                        retiredFiles.Add(oldRel);
                    }
                }
                toBackupRel.Add("manifest.json");

                // Validate target paths have no reparse point before touching anything.
                progress(82, "正在安全检查目标目录并准备原子提交…");
                var knownDirs = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
                using (var pins = new Pins()) {
                    pins.Hold(installRoot);
                    foreach (string rel in toBackupRel) {
                        string target = Path.Combine(installRoot, rel.Replace('/', '\\'));
                        string cur = Path.GetDirectoryName(target);
                        while (!string.IsNullOrEmpty(cur) && !cur.Equals(installRoot, StringComparison.OrdinalIgnoreCase) && !Fs.Attributes(cur).HasValue) {
                            cur = Path.GetDirectoryName(cur);
                        }
                        if (!string.IsNullOrEmpty(cur)) pins.Hold(cur);
                        uint? attr = Fs.Attributes(target);
                        if (attr.HasValue && ((attr.Value & 0x400) != 0 || (attr.Value & 0x10) != 0)) {
                            throw new IOException("拒绝覆盖符号链接或目录冲突项：" + rel);
                        }
                    }
                }

                // Transaction Commit with automatic rollback on any failure.
                Fs.NewDirectory(backupDir);
                var movedBackups = new List<KeyValuePair<string, string>>();
                var installedFiles = new List<string>();
                var createdDirs = new List<string>();

                progress(86, "正在原地应用新版文件（失败将自动完整回滚）…");
                try {
                    foreach (string rel in toBackupRel.OrderBy(x => x, StringComparer.OrdinalIgnoreCase)) {
                        string orig = Path.GetFullPath(Path.Combine(installRoot, rel.Replace('/', '\\')));
                        if (!orig.StartsWith(installFull, StringComparison.OrdinalIgnoreCase)) {
                            throw new InvalidDataException("路径越界：" + rel);
                        }
                        if (Fs.Attributes(orig).HasValue) {
                            string bak = Path.Combine(backupDir, rel.Replace('/', '\\'));
                            Directory.CreateDirectory(Path.GetDirectoryName(bak));
                            File.Move(orig, bak);
                            movedBackups.Add(new KeyValuePair<string, string>(orig, bak));
                        }
                    }

                    foreach (var kv in stagedFiles) {
                        string dest = Path.GetFullPath(Path.Combine(installRoot, kv.Key.Replace('/', '\\')));
                        EnsureParentDirs(installRoot, kv.Key, createdDirs, knownDirs);
                        File.Move(kv.Value, dest);
                        installedFiles.Add(dest);
                    }

                    string finalManifest = Path.Combine(installRoot, "manifest.json");
                    File.Move(stagedManifest, finalManifest);
                    installedFiles.Add(finalManifest);
                } catch (Exception commitEx) {
                    progress(90, "更新提交发生异常，正在自动回滚至更新前状态…");
                    int rollbackFailures = 0;
                    for (int i = installedFiles.Count - 1; i >= 0; i--) {
                        try {
                            if (File.Exists(installedFiles[i])) File.Delete(installedFiles[i]);
                            if (File.Exists(installedFiles[i])) rollbackFailures++;
                        } catch {
                            rollbackFailures++;
                        }
                    }
                    for (int i = createdDirs.Count - 1; i >= 0; i--) {
                        try {
                            if (Directory.Exists(createdDirs[i]) && !Directory.EnumerateFileSystemEntries(createdDirs[i]).Any()) {
                                Directory.Delete(createdDirs[i], false);
                            }
                        } catch { }
                    }
                    for (int i = movedBackups.Count - 1; i >= 0; i--) {
                        string orig = movedBackups[i].Key;
                        string bak = movedBackups[i].Value;
                        try {
                            Directory.CreateDirectory(Path.GetDirectoryName(orig));
                            if (File.Exists(orig)) File.Delete(orig);
                            File.Move(bak, orig);
                        } catch {
                            rollbackFailures++;
                        }
                    }
                    bool remainingBackups = Directory.Exists(backupDir)
                        && Directory.EnumerateFiles(backupDir, "*", SearchOption.AllDirectories).Any();
                    if (rollbackFailures > 0 || remainingBackups) {
                        preserveBackupOnFailure = true;
                        throw new IOException(string.Format(
                            "更新失败且有 {0} 个旧版文件未自动移回原位，已保留完整恢复备份目录：{1}（原错误：{2}）",
                            Math.Max(1, rollbackFailures), backupDir, commitEx.Message), commitEx);
                    }
                    throw;
                }

                // Prune directories that belonged strictly to retired files and are now empty.
                progress(94, "正在清理旧版退役组件与临时备份…");
                var candidateDirs = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
                foreach (string rel in retiredFiles) {
                    string cur = Path.GetDirectoryName(rel.Replace('/', '\\'));
                    while (!string.IsNullOrEmpty(cur)) {
                        candidateDirs.Add(cur);
                        cur = Path.GetDirectoryName(cur);
                    }
                }
                foreach (string relDir in candidateDirs.OrderByDescending(d => d.Length)) {
                    string fullDir = Path.GetFullPath(Path.Combine(installRoot, relDir));
                    if (!fullDir.StartsWith(installFull, StringComparison.OrdinalIgnoreCase)) continue;
                    try {
                        uint? attr = Fs.Attributes(fullDir);
                        if (attr.HasValue && (attr.Value & 0x400) == 0 && (attr.Value & 0x10) != 0) {
                            if (!Directory.EnumerateFileSystemEntries(fullDir).Any()) {
                                Directory.Delete(fullDir, false);
                            }
                        }
                    } catch { }
                }

                // Refresh Uninstall registry display version if this installRoot is registered.
                RefreshUninstallRegistry(installRoot, manifest, registrySubkey);
                progress(98, "更新已就绪！");
            } finally {
                try { if (Directory.Exists(stageDir)) Directory.Delete(stageDir, true); } catch { }
                if (!preserveBackupOnFailure) {
                    try { if (Directory.Exists(backupDir)) Directory.Delete(backupDir, true); } catch { }
                }
            }
        }

        private static bool PathMatchesInstallRoot(string rawValue, string installRoot) {
            if (string.IsNullOrWhiteSpace(rawValue)) return false;
            string v = rawValue.Trim();
            if (v.Length > 1 && v[0] == '"' && v[v.Length - 1] == '"') v = v.Substring(1, v.Length - 2);
            int comma = v.LastIndexOf(',');
            int dummy;
            if (comma > 0 && Int32.TryParse(v.Substring(comma + 1).Trim(), out dummy)) v = v.Substring(0, comma).Trim();
            if (v.Length > 1 && v[0] == '"' && v[v.Length - 1] == '"') v = v.Substring(1, v.Length - 2);
            try {
                string full = Path.GetFullPath(v).TrimEnd('\\');
                return full.Equals(installRoot, StringComparison.OrdinalIgnoreCase)
                    || full.StartsWith(installRoot + "\\", StringComparison.OrdinalIgnoreCase);
            } catch {
                return false;
            }
        }

        public static void RefreshUninstallRegistry(string installRoot, UpdateManifest manifest, string overrideSubkey) {
            string cleanVer = NormalizeCleanVersion(manifest.Version);
            string displayTitle = "Lyria STUDIO " + (manifest.DisplayVersion ?? manifest.Version);
            string entryFull = Path.Combine(installRoot, manifest.EntryExe.Replace('/', '\\'));

            var targets = new List<KeyValuePair<RegistryHive, string>>();
            if (!string.IsNullOrWhiteSpace(overrideSubkey)) {
                targets.Add(new KeyValuePair<RegistryHive, string>(RegistryHive.CurrentUser, overrideSubkey));
            } else {
                targets.Add(new KeyValuePair<RegistryHive, string>(RegistryHive.CurrentUser, @"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"));
                if (IsAdministrator()) {
                    targets.Add(new KeyValuePair<RegistryHive, string>(RegistryHive.LocalMachine, @"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"));
                }
            }

            foreach (var target in targets) {
                try {
                    using (var baseKey = RegistryKey.OpenBaseKey(target.Key, RegistryView.Registry64))
                    using (var root = baseKey.OpenSubKey(target.Value, true)) {
                        if (root == null) continue;
                        foreach (string subName in root.GetSubKeyNames()) {
                            try {
                                using (var sub = root.OpenSubKey(subName, true)) {
                                    if (sub == null) continue;
                                    string name = Convert.ToString(sub.GetValue("DisplayName") ?? "");
                                    string loc = Convert.ToString(sub.GetValue("InstallLocation") ?? "");
                                    string icon = Convert.ToString(sub.GetValue("DisplayIcon") ?? "");
                                    bool isLyria = subName.StartsWith("Lyria", StringComparison.OrdinalIgnoreCase)
                                        || name.StartsWith("Lyria", StringComparison.OrdinalIgnoreCase);
                                    if (!isLyria) continue;
                                    if (!PathMatchesInstallRoot(loc, installRoot) && !PathMatchesInstallRoot(icon, installRoot)) continue;

                                    sub.SetValue("DisplayName", displayTitle);
                                    sub.SetValue("DisplayVersion", cleanVer);
                                    sub.SetValue("InstallLocation", installRoot);
                                    sub.SetValue("DisplayIcon", entryFull + ",0");
                                }
                            } catch { }
                        }
                    }
                } catch { }
            }
        }

        public static int RunInAppUpdate(Options opts, Action<int, string> progress, CancellationToken stop) {
            WaitForProcessExit(opts.WaitPid, progress);
            string installRoot = Fs.Local(opts.InstallRoot);
            AssertNotMuseumArchive(installRoot);
            if (!IsAdministrator() && !opts.Elevated) {
                bool writable = false;
                try { writable = CanWriteDirectory(installRoot); } catch (UnauthorizedAccessException) { writable = false; }
                if (!writable) {
                    return RelaunchElevated(Environment.GetCommandLineArgs().Skip(1).Concat(new[] { "--elevated" }).ToArray());
                }
            }

            string tempWork = Path.Combine(Path.GetTempPath(), "lyria-dl-" + Guid.NewGuid().ToString("N").Substring(0, 12));
            Directory.CreateDirectory(tempWork);
            try {
                string mfFile = Path.Combine(tempWork, "manifest.json");
                string appZip = Path.Combine(tempWork, "app.zip");
                string rtZip = null;

                progress(5, "正在获取版本更新清单…");
                DownloadWithSystemProxy(opts.ManifestUrl, mfFile, progress, 5, 10, "manifest.json", opts.ManifestSha256);
                if (!string.IsNullOrEmpty(opts.ManifestSha256)) {
                    if (!string.Equals(Sha256File(mfFile), opts.ManifestSha256, StringComparison.OrdinalIgnoreCase)) {
                        throw new InvalidDataException("更新清单 SHA-256 校验失败。");
                    }
                }
                string mfText = File.ReadAllText(mfFile, Encoding.UTF8);
                UpdateManifest manifest = ParseManifest(mfText);

                string appShaOverride = !string.IsNullOrEmpty(opts.AppSha256) ? opts.AppSha256 : manifest.AppSha256;
                manifest.AppSha256 = (appShaOverride ?? "").ToLowerInvariant();
                if (!ShaRe.IsMatch(manifest.AppSha256)) throw new InvalidDataException("更新清单缺少 app.zip SHA-256 校验值。");
                DownloadWithSystemProxy(opts.AppUrl, appZip, progress, 12, 36, "app.zip", manifest.AppSha256);

                bool needRuntime = !IsRuntimeUpToDate(installRoot, manifest, allowLegacy064: false, progress: progress);
                if (needRuntime) {
                    if (string.IsNullOrEmpty(opts.RuntimeUrl)) {
                        throw new InvalidDataException("本地运行库需要同步更新，但未提供 runtime.zip 下载地址。");
                    }
                    rtZip = Path.Combine(tempWork, "runtime.zip");
                    string rtShaOverride = !string.IsNullOrEmpty(opts.RuntimeSha256) ? opts.RuntimeSha256 : manifest.RuntimeSha256;
                    manifest.RuntimeSha256 = (rtShaOverride ?? "").ToLowerInvariant();
                    if (!ShaRe.IsMatch(manifest.RuntimeSha256)) throw new InvalidDataException("更新清单缺少 runtime.zip SHA-256 校验值。");
                    DownloadWithSystemProxy(opts.RuntimeUrl, rtZip, progress, 36, 47, "runtime.zip", manifest.RuntimeSha256);
                } else {
                    progress(47, "共享运行库已为最新，已自动跳过大包下载！");
                }

                ApplyInPlace(installRoot, manifest, mfText, appZip, rtZip, opts.RegistrySubkey, progress, stop);
                progress(100, "更新完成，即将重启 Lyria " + manifest.DisplayVersion + "！");
                LaunchAfterSuccess(opts, installRoot, manifest);
                return 0;
            } finally {
                try { if (Directory.Exists(tempWork)) Directory.Delete(tempWork, true); } catch { }
            }
        }

        public static int RunLocalUpdate(Options opts, Action<int, string> progress, CancellationToken stop) {
            WaitForProcessExit(opts.WaitPid, progress);
            string installRoot = Fs.Local(opts.InstallRoot);
            AssertNotMuseumArchive(installRoot);
            if (!IsAdministrator() && !opts.Elevated) {
                bool writable = false;
                try { writable = CanWriteDirectory(installRoot); } catch (UnauthorizedAccessException) { writable = false; }
                if (!writable) {
                    return RelaunchElevated(Environment.GetCommandLineArgs().Skip(1).Concat(new[] { "--elevated" }).ToArray());
                }
            }
            string mfText = File.ReadAllText(opts.ManifestPath, Encoding.UTF8);
            UpdateManifest manifest = ParseManifest(mfText);
            string rtZip = null;
            if (!string.IsNullOrEmpty(opts.RuntimeZipPath) && File.Exists(opts.RuntimeZipPath) && !IsRuntimeUpToDate(installRoot, manifest, allowLegacy064: false, progress: progress)) {
                rtZip = opts.RuntimeZipPath;
            }
            ApplyInPlace(installRoot, manifest, mfText, opts.AppZipPath, rtZip, opts.RegistrySubkey, progress, stop);
            progress(100, "更新完成！");
            LaunchAfterSuccess(opts, installRoot, manifest);
            return 0;
        }

        [DllImport("user32.dll")]
        private static extern IntPtr GetShellWindow();
        [DllImport("user32.dll")]
        private static extern uint GetWindowThreadProcessId(IntPtr hWnd, out uint lpdwProcessId);
        [DllImport("kernel32.dll", SetLastError = true)]
        private static extern IntPtr OpenProcess(uint access, bool inherit, uint pid);
        [DllImport("kernel32.dll", SetLastError = true)]
        private static extern bool CloseHandle(IntPtr h);
        [DllImport("advapi32.dll", SetLastError = true)]
        private static extern bool OpenProcessToken(IntPtr proc, uint desiredAccess, out IntPtr token);
        [DllImport("advapi32.dll", SetLastError = true)]
        private static extern bool DuplicateTokenEx(IntPtr existingToken, uint desiredAccess, IntPtr tokenAttrs, int impersonationLevel, int tokenType, out IntPtr newToken);
        [StructLayout(LayoutKind.Sequential, CharSet = CharSet.Unicode)]
        private struct STARTUPINFOW {
            public int cb;
            public string lpReserved, lpDesktop, lpTitle;
            public int dwX, dwY, dwXSize, dwYSize, dwXCountChars, dwYCountChars, dwFillAttribute, dwFlags;
            public short wShowWindow, cbReserved2;
            public IntPtr lpReserved2, hStdInput, hStdOutput, hStdError;
        }
        [StructLayout(LayoutKind.Sequential)]
        private struct PROCESS_INFORMATION {
            public IntPtr hProcess, hThread;
            public uint dwProcessId, dwThreadId;
        }
        [DllImport("advapi32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
        private static extern bool CreateProcessWithTokenW(
            IntPtr hToken, int dwLogonFlags, string lpApplicationName, string lpCommandLine,
            int dwCreationFlags, IntPtr lpEnvironment, string lpCurrentDirectory,
            ref STARTUPINFOW lpStartupInfo, out PROCESS_INFORMATION lpProcessInformation);

        public static void StartProcessDeElevated(string exePath, string workingDir) {
            if (!File.Exists(exePath)) return;
            if (IsAdministrator()) {
                IntPtr shellProc = IntPtr.Zero, shellToken = IntPtr.Zero, primaryToken = IntPtr.Zero;
                try {
                    IntPtr hwnd = GetShellWindow();
                    uint pid;
                    if (hwnd != IntPtr.Zero && GetWindowThreadProcessId(hwnd, out pid) != 0 && pid != 0) {
                        shellProc = OpenProcess(0x1000, false, pid); // PROCESS_QUERY_LIMITED_INFORMATION
                        if (shellProc != IntPtr.Zero && OpenProcessToken(shellProc, 0x0002, out shellToken)) { // TOKEN_DUPLICATE
                            // MAXIMUM_ALLOWED=0x02000000, SecurityImpersonation=2, TokenPrimary=1
                            if (DuplicateTokenEx(shellToken, 0x02000000, IntPtr.Zero, 2, 1, out primaryToken)) {
                                var si = new STARTUPINFOW();
                                si.cb = Marshal.SizeOf(typeof(STARTUPINFOW));
                                PROCESS_INFORMATION pi;
                                string cmdLine = "\"" + exePath + "\"";
                                if (CreateProcessWithTokenW(primaryToken, 0, exePath, cmdLine, 0, IntPtr.Zero, workingDir, ref si, out pi)) {
                                    if (pi.hThread != IntPtr.Zero) CloseHandle(pi.hThread);
                                    if (pi.hProcess != IntPtr.Zero) CloseHandle(pi.hProcess);
                                    return;
                                }
                            }
                        }
                    }
                } catch {
                } finally {
                    if (primaryToken != IntPtr.Zero) CloseHandle(primaryToken);
                    if (shellToken != IntPtr.Zero) CloseHandle(shellToken);
                    if (shellProc != IntPtr.Zero) CloseHandle(shellProc);
                }
            }
            Process.Start(new ProcessStartInfo(exePath) { WorkingDirectory = workingDir });
        }

        private static void LaunchAfterSuccess(Options opts, string installRoot, UpdateManifest manifest) {
            if (opts.Silent) return;
            string defaultExe = Path.GetFullPath(Path.Combine(installRoot, manifest.EntryExe.Replace('/', '\\')));
            string restart = defaultExe;
            if (!string.IsNullOrEmpty(opts.RestartExe)) {
                try {
                    string cand = Fs.Local(opts.RestartExe);
                    if (Fs.Within(cand, installRoot) && cand.EndsWith(".exe", StringComparison.OrdinalIgnoreCase)) {
                        restart = cand;
                    }
                } catch {
                    restart = defaultExe;
                }
            }
            try {
                if (File.Exists(restart)) {
                    StartProcessDeElevated(restart, Path.GetDirectoryName(restart));
                }
            } catch { }
        }

        private static int RelaunchElevated(string[] args) {
            string self = Application.ExecutablePath;
            string joined = string.Join(" ", args.Select(a => "\"" + a.Replace("\"", "\\\"") + "\""));
            var psi = new ProcessStartInfo(self, joined) { Verb = "runas", UseShellExecute = true };
            using (var proc = Process.Start(psi)) {
                proc.WaitForExit();
                return proc.ExitCode;
            }
        }

        public static void ExtractEmbeddedPatchPayload(string exePath, string outManifest, string outAppZip) {
            using (var fs = new FileStream(exePath, FileMode.Open, FileAccess.Read, FileShare.Read)) {
                if (fs.Length < 112) throw new InvalidDataException("升级补丁尾部信息不完整。");
                fs.Seek(-112, SeekOrigin.End);
                byte[] magic;
                long mfOff, mfLen, appOff, appLen;
                byte[] mfSha, appSha;
                using (var br = new BinaryReader(fs, Encoding.UTF8, true)) {
                    magic = br.ReadBytes(16);
                    for (int i = 0; i < 16; i++) {
                        if (magic[i] != PatchMagic[i]) throw new InvalidDataException("无效的 Lyria 离线增量更新包签名。");
                    }
                    mfOff = br.ReadInt64();
                    mfLen = br.ReadInt64();
                    mfSha = br.ReadBytes(32);
                    appOff = br.ReadInt64();
                    appLen = br.ReadInt64();
                    appSha = br.ReadBytes(32);
                }
                if (mfOff <= 0 || mfLen <= 0 || appOff < mfOff + mfLen || appOff + appLen > fs.Length - 112) {
                    throw new InvalidDataException("升级补丁载荷范围越界。");
                }
                Action<long, long, byte[], string, string, bool> copySlice = (off, len, expected, dstPath, label, allowGzip) => {
                    fs.Seek(off, SeekOrigin.Begin);
                    byte[] buf = new byte[1024 * 1024];
                    long rem = len;
                    bool checkMagic = allowGzip;
                    bool isGzip = false;
                    string tempRaw = allowGzip ? (dstPath + ".raw") : dstPath;
                    using (var dst = new FileStream(tempRaw, FileMode.Create, FileAccess.Write, FileShare.None))
                    using (var sha = SHA256.Create()) {
                        while (rem > 0) {
                            int n = fs.Read(buf, 0, (int)Math.Min(buf.Length, rem));
                            if (n <= 0) throw new EndOfStreamException("读取内嵌载荷意外结束：" + label);
                            if (checkMagic) {
                                isGzip = (n >= 2 && buf[0] == 0x1F && buf[1] == 0x8B);
                                checkMagic = false;
                            }
                            sha.TransformBlock(buf, 0, n, null, 0);
                            dst.Write(buf, 0, n);
                            rem -= n;
                        }
                        sha.TransformFinalBlock(new byte[0], 0, 0);
                        byte[] actual = sha.Hash;
                        for (int i = 0; i < 32; i++) {
                            if (actual[i] != expected[i]) throw new InvalidDataException("内嵌补丁 SHA-256 校验失败：" + label);
                        }
                    }
                    if (allowGzip) {
                        if (isGzip) {
                            using (var inFs = new FileStream(tempRaw, FileMode.Open, FileAccess.Read, FileShare.Read))
                            using (var gz = new GZipStream(inFs, CompressionMode.Decompress))
                            using (var outFs = new FileStream(dstPath, FileMode.Create, FileAccess.Write, FileShare.None)) {
                                gz.CopyTo(outFs);
                            }
                            try { File.Delete(tempRaw); } catch { }
                        } else {
                            if (File.Exists(dstPath)) File.Delete(dstPath);
                            File.Move(tempRaw, dstPath);
                        }
                    }
                };
                copySlice(mfOff, mfLen, mfSha, outManifest, "manifest.json", true);
                copySlice(appOff, appLen, appSha, outAppZip, "app.zip", false);
            }
        }

        public static string NormalizeExistingInstallRoot(string selectedPath) {
            string local = Fs.Local(selectedPath);
            string leaf = Path.GetFileName(local);
            if (leaf.Equals("v0.6.4", StringComparison.OrdinalIgnoreCase)) {
                return Fs.Local(Path.GetDirectoryName(local));
            }
            if (leaf.Equals("app", StringComparison.OrdinalIgnoreCase)) {
                string parent = Path.GetDirectoryName(local);
                if (!string.IsNullOrEmpty(parent) && (
                    File.Exists(Path.Combine(local, "Lyria.exe"))
                    || File.Exists(Path.Combine(parent, "manifest.json"))
                    || Directory.Exists(Path.Combine(parent, "shared-runtime"))
                )) {
                    return Fs.Local(parent);
                }
            }
            return local;
        }

        public static string Normalize064InstallRoot(string selectedPath) {
            return NormalizeExistingInstallRoot(selectedPath);
        }

        public static string DetectExistingInstallVersion(string installRoot) {
            if (string.IsNullOrWhiteSpace(installRoot)) return "";
            try {
                string root = NormalizeExistingInstallRoot(installRoot);
                if (!File.Exists(Path.Combine(root, @"shared-runtime\lyria-shared-runtime.json"))) {
                    return "";
                }
                if (File.Exists(Path.Combine(root, @"app\Lyria.exe"))) {
                    string mfPath = Path.Combine(root, "manifest.json");
                    if (File.Exists(mfPath)) {
                        try {
                            var js = new JavaScriptSerializer { MaxJsonLength = 64 * 1024 * 1024 };
                            var doc = js.Deserialize<Dictionary<string, object>>(File.ReadAllText(mfPath, Encoding.UTF8));
                            if (doc != null) {
                                string disp = doc.ContainsKey("display_version") ? Convert.ToString(doc["display_version"]) : "";
                                string ver = doc.ContainsKey("version") ? Convert.ToString(doc["version"]) : "";
                                string picked = !string.IsNullOrWhiteSpace(disp) ? disp : ver;
                                if (!string.IsNullOrWhiteSpace(picked)) return picked.Trim();
                            }
                        } catch { }
                    }
                    return "v0.7.x";
                }
                if (File.Exists(Path.Combine(root, @"v0.6.4\Lyria.exe"))) {
                    string oldMf = Path.Combine(root, "base-files.json");
                    if (File.Exists(oldMf)) {
                        try {
                            var js = new JavaScriptSerializer { MaxJsonLength = 64 * 1024 * 1024 };
                            var doc = js.Deserialize<Dictionary<string, object>>(File.ReadAllText(oldMf, Encoding.UTF8));
                            if (doc != null && doc.ContainsKey("version")) {
                                string oldVer = (Convert.ToString(doc["version"]) ?? "").Trim();
                                if (!string.IsNullOrEmpty(oldVer)) {
                                    return "v" + oldVer.TrimStart('v', 'V');
                                }
                            }
                        } catch { }
                    }
                    return "v0.6.4";
                }
            } catch { }
            return "";
        }

        public static List<string> FindUpdatableInstalls() {
            var candidates = new List<string>();
            Action<string> add = p => {
                if (!string.IsNullOrWhiteSpace(p)) {
                    try { candidates.Add(NormalizeExistingInstallRoot(p)); } catch { }
                }
            };

            foreach (var hive in new[] { RegistryHive.CurrentUser, RegistryHive.LocalMachine }) {
                try {
                    using (var baseKey = RegistryKey.OpenBaseKey(hive, RegistryView.Registry64))
                    using (var root = baseKey.OpenSubKey(@"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall", false)) {
                        if (root == null) continue;
                        foreach (string subName in root.GetSubKeyNames()) {
                            using (var sub = root.OpenSubKey(subName, false)) {
                                if (sub == null) continue;
                                string name = Convert.ToString(sub.GetValue("DisplayName") ?? "");
                                if (subName.IndexOf("Lyria", StringComparison.OrdinalIgnoreCase) >= 0
                                    || name.IndexOf("Lyria", StringComparison.OrdinalIgnoreCase) >= 0) {
                                    add(Convert.ToString(sub.GetValue("InstallLocation") ?? ""));
                                    string iconRaw = Convert.ToString(sub.GetValue("DisplayIcon") ?? "").Split(',')[0].Trim('"');
                                    if (!string.IsNullOrWhiteSpace(iconRaw)) {
                                        add(Path.GetDirectoryName(iconRaw));
                                    }
                                }
                            }
                        }
                    }
                } catch { }
            }

            string localApp = Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData);
            if (!string.IsNullOrEmpty(localApp)) {
                string progs = Path.Combine(localApp, "Programs");
                add(Path.Combine(progs, "Lyria"));
                add(Path.Combine(progs, "Lyria STUDIO"));
                add(Path.Combine(progs, "Lyria-v0.6.4-Beta"));
                add(Path.Combine(progs, "Lyria-v0.7.0-Beta"));
                add(Path.Combine(progs, "Lyria-v0.7.1-Beta"));
                add(Path.Combine(progs, "Lyria-v0.7.2-Beta"));
                try {
                    if (Directory.Exists(progs)) {
                        foreach (string d in Directory.GetDirectories(progs, "Lyria*")) add(d);
                    }
                } catch { }
            }
            string pf = Environment.GetFolderPath(Environment.SpecialFolder.ProgramFiles);
            if (!string.IsNullOrEmpty(pf)) {
                add(Path.Combine(pf, "Lyria"));
                add(Path.Combine(pf, "Lyria STUDIO"));
            }
            string selfDir = Path.GetDirectoryName(Application.ExecutablePath);
            if (!string.IsNullOrEmpty(selfDir)) {
                add(selfDir);
                add(Path.Combine(selfDir, "package"));
                add(Path.Combine(selfDir, "Lyria-v0.6.4-Portable"));
                add(Path.Combine(selfDir, "Lyria-v0.6.4-Portable-Windows-x64"));
                try {
                    foreach (string d in Directory.GetDirectories(selfDir, "Lyria*")) add(d);
                } catch { }
            }

            var verified = new List<string>();
            var seen = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
            foreach (string root in candidates) {
                if (!seen.Add(root)) continue;
                try {
                    AssertNotMuseumArchive(root);
                } catch {
                    continue;
                }
                if (!string.IsNullOrEmpty(DetectExistingInstallVersion(root))) {
                    verified.Add(root);
                }
            }
            return verified;
        }

        public static List<string> Find064Installs() {
            return FindUpdatableInstalls();
        }

        private static void AssertNoRunningLyriaInRoot(string installRoot) {
            string rootPrefix = installRoot.TrimEnd('\\') + "\\";
            Process[] procs = Process.GetProcessesByName("Lyria");
            foreach (Process p in procs) {
                try {
                    if (!p.HasExited && p.MainModule != null) {
                        string exePath = p.MainModule.FileName;
                        if (!string.IsNullOrEmpty(exePath) && exePath.StartsWith(rootPrefix, StringComparison.OrdinalIgnoreCase)) {
                            throw new IOException("检测到目标目录中的 Lyria 正在运行，请先保存工程并关闭软件后再执行升级。");
                        }
                    }
                } catch (IOException) {
                    throw;
                } catch {
                } finally {
                    try { p.Dispose(); } catch { }
                }
            }
        }

        public static int RunPatchFrom064(Options opts, Action<int, string> progress, CancellationToken stop) {
            string installRoot = NormalizeExistingInstallRoot(opts.PatchDir ?? opts.InstallRoot);
            AssertNotMuseumArchive(installRoot);
            bool hasAppExe = File.Exists(Path.Combine(installRoot, @"app\Lyria.exe"));
            bool has064Exe = File.Exists(Path.Combine(installRoot, @"v0.6.4\Lyria.exe"));
            if (!hasAppExe && !has064Exe) {
                throw new DirectoryNotFoundException("所选目录未包含有效的 Lyria 安装或便携版（未找到 app\\Lyria.exe 或 v0.6.4\\Lyria.exe）：" + installRoot);
            }
            if (opts.WaitPid > 0) {
                WaitForProcessExit(opts.WaitPid, progress);
            } else {
                AssertNoRunningLyriaInRoot(installRoot);
            }
            if (!IsAdministrator() && !opts.Elevated) {
                bool writable = false;
                try { writable = CanWriteDirectory(installRoot); } catch (UnauthorizedAccessException) { writable = false; }
                if (!writable) {
                    return RelaunchElevated(Environment.GetCommandLineArgs().Skip(1).Concat(new[] { "--elevated" }).ToArray());
                }
            }

            string tmp = Path.Combine(Path.GetTempPath(), "lyria-064-patch-" + Guid.NewGuid().ToString("N").Substring(0, 12));
            Directory.CreateDirectory(tmp);
            try {
                progress(10, "正在校验内置增量更新包载荷…");
                string mfFile = Path.Combine(tmp, "manifest.json");
                string appZip = Path.Combine(tmp, "app.zip");
                ExtractEmbeddedPatchPayload(Application.ExecutablePath, mfFile, appZip);
                string mfText = File.ReadAllText(mfFile, Encoding.UTF8);
                UpdateManifest manifest = ParseManifest(mfText);
                if (!IsRuntimeUpToDate(installRoot, manifest, allowLegacy064: true, progress: progress)) {
                    throw new IOException("当前目录共享运行库不完整或已与新版不再兼容，请下载完整 v0.7.3 安装包进行安装。");
                }
                ApplyInPlace(installRoot, manifest, mfText, appZip, null, opts.RegistrySubkey, progress, stop);
                progress(100, "已成功将 Lyria 原地升级至 " + manifest.DisplayVersion + "！");
                LaunchAfterSuccess(opts, installRoot, manifest);
                return 0;
            } finally {
                try { if (Directory.Exists(tmp)) Directory.Delete(tmp, true); } catch { }
            }
        }
    }

    internal sealed class ProgressForm : Form {
        private readonly ProgressBar bar;
        private readonly Label status;
        private readonly Button actionBtn;
        private readonly CancellationTokenSource cts = new CancellationTokenSource();
        private bool finished = false;
        private int exitCode = 1;

        public int ResultCode { get { return exitCode; } }

        public ProgressForm(Func<Action<int, string>, CancellationToken, int> work, string heading) {
            Text = heading;
            Width = 540;
            Height = 200;
            FormBorderStyle = FormBorderStyle.FixedDialog;
            MaximizeBox = false;
            StartPosition = FormStartPosition.CenterScreen;
            BackColor = Color.FromArgb(249, 247, 252);
            Font = new Font("Microsoft YaHei UI", 9.5f);
            try { Icon = Icon.ExtractAssociatedIcon(Application.ExecutablePath); } catch { }

            var title = new Label {
                Text = heading,
                Location = new Point(22, 18),
                AutoSize = true,
                Font = new Font("Microsoft YaHei UI", 12f, FontStyle.Bold),
                ForeColor = Color.FromArgb(46, 36, 61)
            };
            bar = new ProgressBar { Location = new Point(22, 58), Size = new Size(480, 22), Minimum = 0, Maximum = 100 };
            status = new Label { Location = new Point(22, 92), Size = new Size(480, 24), Text = "正在准备更新…", ForeColor = Color.FromArgb(98, 64, 141) };
            actionBtn = new Button { Text = "取消", Location = new Point(406, 124), Size = new Size(96, 30) };
            actionBtn.Click += (s, e) => { if (!finished) cts.Cancel(); else Close(); };
            Controls.AddRange(new Control[] { title, bar, status, actionBtn });

            Shown += async (s, e) => {
                try {
                    exitCode = await Task.Run(() => work((pct, msg) => {
                        try {
                            BeginInvoke((Action)(() => {
                                bar.Value = Math.Max(0, Math.Min(100, pct));
                                status.Text = msg;
                            }));
                        } catch { }
                    }, cts.Token));
                    finished = true;
                    Close();
                } catch (Exception ex) {
                    finished = true;
                    exitCode = 1;
                    actionBtn.Text = "关闭";
                    status.Text = "更新失败，已保持原版本：" + ex.Message;
                    MessageBox.Show(this, "原地更新失败（已安全回滚）：\r\n" + ex.Message, "Lyria 更新", MessageBoxButtons.OK, MessageBoxIcon.Error);
                    Close();
                }
            };
        }
    }

#if PATCH_FROM_064
    internal sealed class PatchForm : Form {
        private readonly ComboBox dirBox;
        private readonly Button browseBtn;
        private readonly CheckBox launchBox;
        private readonly ProgressBar bar;
        private readonly Label statusLabel;
        private readonly Button runBtn;
        private bool running = false;

        public PatchForm(Options opts) {
            Text = "Lyria v0.7.3 测试版 · 离线增量更新向导";
            Width = 600;
            Height = 320;
            FormBorderStyle = FormBorderStyle.FixedDialog;
            MaximizeBox = false;
            StartPosition = FormStartPosition.CenterScreen;
            BackColor = Color.FromArgb(249, 247, 252);
            Font = new Font("Microsoft YaHei UI", 9.5f);
            try { Icon = Icon.ExtractAssociatedIcon(Application.ExecutablePath); } catch { }

            var title = new Label {
                Text = "Lyria 离线增量升级（支持 v0.6.4 / v0.7.x → v0.7.3）",
                Location = new Point(22, 18),
                AutoSize = true,
                Font = new Font("Microsoft YaHei UI", 13.5f, FontStyle.Bold),
                ForeColor = Color.FromArgb(46, 36, 61)
            };
            var sub = new Label {
                Text = "无需重下 600 MB 运行库，原地更新主程序并完整保留配置、工程、模型与显卡加速扩展。",
                Location = new Point(22, 50),
                Size = new Size(540, 22),
                ForeColor = Color.FromArgb(108, 96, 123)
            };
            var dirLabel = new Label {
                Text = "请选择本机已有的 Lyria 安装目录或便携版根目录（支持 v0.6.4 / v0.7.0 / v0.7.1 / v0.7.2）：",
                Location = new Point(22, 86),
                AutoSize = true
            };
            dirBox = new ComboBox { Location = new Point(22, 112), Size = new Size(444, 26), DropDownStyle = ComboBoxStyle.DropDown };
            var detected = UpdateCore.FindUpdatableInstalls();
            foreach (string d in detected) dirBox.Items.Add(d);
            if (!string.IsNullOrEmpty(opts.PatchDir)) dirBox.Text = opts.PatchDir;
            else if (detected.Count > 0) dirBox.SelectedIndex = 0;

            browseBtn = new Button { Text = "浏览…", Location = new Point(474, 110), Size = new Size(88, 28) };
            browseBtn.Click += (s, e) => {
                using (var fbd = new FolderBrowserDialog { SelectedPath = dirBox.Text }) {
                    if (fbd.ShowDialog(this) == DialogResult.OK) dirBox.Text = fbd.SelectedPath;
                }
            };
            launchBox = new CheckBox { Text = "升级完成后启动 Lyria v0.7.3 测试版", Checked = true, Location = new Point(22, 152), AutoSize = true };
            bar = new ProgressBar { Location = new Point(22, 186), Size = new Size(540, 22) };
            statusLabel = new Label {
                Text = "未自动发现现有安装目录，请点击「浏览…」手动选择。",
                Location = new Point(22, 214),
                Size = new Size(540, 22),
                ForeColor = Color.FromArgb(98, 64, 141)
            };
            Action refreshDetectedStatus = () => {
                string rawText = dirBox.Text.Trim();
                if (string.IsNullOrEmpty(rawText)) {
                    statusLabel.Text = "未自动发现现有安装目录，请点击「浏览…」手动选择。";
                    return;
                }
                string detectedVer = UpdateCore.DetectExistingInstallVersion(rawText);
                if (!string.IsNullOrEmpty(detectedVer)) {
                    statusLabel.Text = "已识别目标目录当前版本：" + detectedVer + "，点击下方按钮即可离线升级至 v0.7.3 测试版。";
                } else {
                    statusLabel.Text = "未在该目录识别到有效的 Lyria 安装或便携版，请确认选择了含 app 或 v0.6.4 与 shared-runtime 的根目录。";
                }
            };
            dirBox.TextChanged += (s, e) => refreshDetectedStatus();
            refreshDetectedStatus();
            runBtn = new Button {
                Text = "立即原地升级",
                Location = new Point(442, 242),
                Size = new Size(120, 32),
                BackColor = Color.FromArgb(98, 64, 141),
                ForeColor = Color.White,
                FlatStyle = FlatStyle.Flat
            };
            runBtn.Click += async (s, e) => {
                if (running) return;
                string selected = dirBox.Text.Trim();
                if (string.IsNullOrWhiteSpace(selected)) {
                    MessageBox.Show(this, "请先选择有效的 Lyria 安装目录或便携版根目录。", "提示", MessageBoxButtons.OK, MessageBoxIcon.Warning);
                    return;
                }
                running = true;
                runBtn.Enabled = false;
                browseBtn.Enabled = false;
                dirBox.Enabled = false;
                opts.PatchDir = selected;
                opts.Silent = false;
                bool launch = launchBox.Checked;
                try {
                    var runOpts = new Options {
                        PatchDir = selected,
                        Silent = true, // handle launch explicitly after MessageBox
                        Elevated = opts.Elevated,
                        RegistrySubkey = opts.RegistrySubkey
                    };
                    await Task.Run(() => UpdateCore.RunPatchFrom064(runOpts, (pct, msg) => {
                        BeginInvoke((Action)(() => {
                            bar.Value = Math.Max(0, Math.Min(100, pct));
                            statusLabel.Text = msg;
                        }));
                    }, CancellationToken.None));
                    MessageBox.Show(this, "Lyria 已原地升级至 v0.7.3 测试版！", "升级完成", MessageBoxButtons.OK, MessageBoxIcon.Information);
                    if (launch) {
                        string exe = Path.Combine(UpdateCore.NormalizeExistingInstallRoot(selected), @"app\Lyria.exe");
                        if (File.Exists(exe)) UpdateCore.StartProcessDeElevated(exe, Path.GetDirectoryName(exe));
                    }
                    Close();
                } catch (Exception ex) {
                    running = false;
                    runBtn.Enabled = true;
                    browseBtn.Enabled = true;
                    dirBox.Enabled = true;
                    MessageBox.Show(this, "升级失败（已自动保留或回滚原版本）：\r\n" + ex.Message, "错误", MessageBoxButtons.OK, MessageBoxIcon.Error);
                }
            };
            Controls.AddRange(new Control[] { title, sub, dirLabel, dirBox, browseBtn, launchBox, bar, statusLabel, runBtn });
        }
    }
#endif

    internal static class Program {
        private static Options ParseArgs(string[] args) {
            var opts = new Options();
            for (int i = 0; i < args.Length; i++) {
                string a = args[i];
                Func<string> next = () => (i + 1 < args.Length) ? args[++i] : "";
                if (a == "--mode") opts.Mode = next();
                else if (a == "--install-root") opts.InstallRoot = next();
                else if (a == "--wait-pid") { int pid; if (Int32.TryParse(next(), out pid)) opts.WaitPid = pid; }
                else if (a == "--manifest-url") opts.ManifestUrl = next();
                else if (a == "--manifest-sha256") opts.ManifestSha256 = next();
                else if (a == "--app-url") opts.AppUrl = next();
                else if (a == "--app-sha256") opts.AppSha256 = next();
                else if (a == "--runtime-url") opts.RuntimeUrl = next();
                else if (a == "--runtime-sha256") opts.RuntimeSha256 = next();
                else if (a == "--manifest") opts.ManifestPath = next();
                else if (a == "--app-zip") opts.AppZipPath = next();
                else if (a == "--runtime-zip") opts.RuntimeZipPath = next();
                else if (a == "--restart-exe") opts.RestartExe = next();
                else if (a == "--registry-subkey") opts.RegistrySubkey = next();
                else if (a == "--dir") opts.PatchDir = next();
                else if (a == "--silent") opts.Silent = true;
                else if (a == "--elevated") opts.Elevated = true;
            }
            return opts;
        }

        [STAThread]
        private static int Main(string[] args) {
            Options opts = ParseArgs(args);
#if PATCH_FROM_064
            if (opts.Silent) {
                try {
                    return UpdateCore.RunPatchFrom064(opts, (p, m) => Console.WriteLine(p + "% " + m), CancellationToken.None);
                } catch (Exception ex) {
                    Console.Error.WriteLine(ex.Message);
                    return 1;
                }
            }
            Application.EnableVisualStyles();
            Application.SetCompatibleTextRenderingDefault(false);
            Application.Run(new PatchForm(opts));
            return 0;
#else
            Func<Action<int, string>, CancellationToken, int> work = (progress, stop) => {
                if (string.Equals(opts.Mode, "local", StringComparison.OrdinalIgnoreCase)) {
                    return UpdateCore.RunLocalUpdate(opts, progress, stop);
                }
                return UpdateCore.RunInAppUpdate(opts, progress, stop);
            };
            if (opts.Silent) {
                try {
                    return work((p, m) => Console.WriteLine(p + "% " + m), CancellationToken.None);
                } catch (Exception ex) {
                    Console.Error.WriteLine(ex.Message);
                    return 1;
                }
            }
            Application.EnableVisualStyles();
            Application.SetCompatibleTextRenderingDefault(false);
            var form = new ProgressForm(work, "正在更新 Lyria STUDIO…");
            Application.Run(form);
            return form.ResultCode;
#endif
        }
    }
}
