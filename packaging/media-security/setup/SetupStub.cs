using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.IO.Compression;
using System.Linq;
using System.Runtime.InteropServices;
using System.Security.Cryptography;
using System.Security.Principal;
using System.Text;
using System.Threading.Tasks;
using System.Web.Script.Serialization;
using System.Windows.Forms;
using Microsoft.Win32;

[assembly: System.Reflection.AssemblyProduct("Lyria STUDIO")]
[assembly: System.Reflection.AssemblyTitle("Lyria v0.7.3 测试版安装程序")]
[assembly: System.Reflection.AssemblyVersion("0.7.3.0")]
[assembly: System.Reflection.AssemblyFileVersion("0.7.3.0")]
[assembly: System.Reflection.AssemblyInformationalVersion("v0.7.3 测试版")]

namespace LyriaSetup {
    static class Program {
        private static readonly byte[] Magic = new byte[] {
            (byte)'L',(byte)'Y',(byte)'R',(byte)'I',(byte)'A',(byte)'0',(byte)'7',(byte)'0',
            (byte)'S',(byte)'E',(byte)'T',(byte)'U',(byte)'P', 0, 0, 0
        };

        struct Footer {
            public long Offset;
            public long Length;
            public byte[] Sha256;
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

        static void StartProcessDeElevated(string exePath, string workingDir) {
            if (!File.Exists(exePath)) return;
            if (IsAdministrator()) {
                IntPtr shellProc = IntPtr.Zero, shellToken = IntPtr.Zero, primaryToken = IntPtr.Zero;
                try {
                    IntPtr hwnd = GetShellWindow();
                    uint pid;
                    if (hwnd != IntPtr.Zero && GetWindowThreadProcessId(hwnd, out pid) != 0 && pid != 0) {
                        shellProc = OpenProcess(0x1000, false, pid);
                        if (shellProc != IntPtr.Zero && OpenProcessToken(shellProc, 0x0002, out shellToken)) {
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

        static void AssertSafeInstallAncestors(string targetDir) {
            var chain = new Stack<string>();
            string cur = targetDir;
            while (!string.IsNullOrEmpty(cur)) {
                chain.Push(cur);
                string parent = Path.GetDirectoryName(cur);
                if (string.Equals(parent, cur, StringComparison.OrdinalIgnoreCase)) break;
                cur = parent;
            }
            while (chain.Count > 0) {
                string seg = chain.Pop();
                if (File.Exists(Path.Combine(seg, "LYRIA_MUSEUM_ARCHIVE.json"))
                    || File.Exists(Path.Combine(seg, @"evidence\archive-receipt.json"))) {
                    throw new InvalidOperationException("禁止覆盖安装到馆藏只读归档目录：" + seg);
                }
                uint? attr = Fs.Attributes(seg);
                if (attr.HasValue) {
                    if ((attr.Value & 0x400) != 0) {
                        throw new IOException("拒绝写入符号链接或目录联接点（Reparse Point）路径：" + seg);
                    }
                    if ((attr.Value & 0x10) == 0) {
                        throw new IOException("目标路径祖先已被普通文件占用：" + seg);
                    }
                }
            }
        }

        static Footer ReadFooter(string exePath) {
            using (var fs = new FileStream(exePath, FileMode.Open, FileAccess.Read, FileShare.Read)) {
                if (fs.Length < 64) throw new InvalidDataException("安装包结构不完整。");
                fs.Seek(-64, SeekOrigin.End);
                using (var br = new BinaryReader(fs, Encoding.UTF8, true)) {
                    byte[] magic = br.ReadBytes(16);
                    for (int i = 0; i < 16; i++) {
                        if (magic[i] != Magic[i]) throw new InvalidDataException("未检测到有效的 Lyria v0.7.3 安装载荷头。");
                    }
                    long offset = br.ReadInt64();
                    long length = br.ReadInt64();
                    byte[] sha = br.ReadBytes(32);
                    if (offset <= 0 || length <= 0 || offset + length > fs.Length - 64) {
                        throw new InvalidDataException("安装包载荷偏移越界。");
                    }
                    return new Footer { Offset = offset, Length = length, Sha256 = sha };
                }
            }
        }

        static bool IsSha256Hex(string s) {
            if (string.IsNullOrEmpty(s) || s.Length != 64) return false;
            foreach (char c in s) {
                bool hex = (c >= '0' && c <= '9') || (c >= 'a' && c <= 'f') || (c >= 'A' && c <= 'F');
                if (!hex) return false;
            }
            return true;
        }

        static string ComputePinnedSha256(string fullPath, Pins pins) {
            using (var fs = pins.Read(fullPath))
            using (var sha = SHA256.Create()) {
                byte[] hash = sha.ComputeHash(fs);
                var sb = new StringBuilder(64);
                foreach (byte b in hash) sb.Append(b.ToString("x2"));
                return sb.ToString();
            }
        }

        static HashSet<string> VerifyExistingInstallIdentity(string targetDir, Pins pins) {
            var managed = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
            if (!Directory.Exists(targetDir)) return managed;
            bool hasAny = false;
            using (var en = Directory.EnumerateFileSystemEntries(targetDir).GetEnumerator()) {
                hasAny = en.MoveNext();
            }
            if (!hasAny) return managed;

            var js = new JavaScriptSerializer { MaxJsonLength = 64 * 1024 * 1024 };

            string newMf = Path.Combine(targetDir, "manifest.json");
            if (pins.HasFile(newMf)) {
                try {
                    string text;
                    using (var fs = pins.Read(newMf))
                    using (var sr = new StreamReader(fs, Encoding.UTF8)) text = sr.ReadToEnd();
                    var doc = js.Deserialize<Dictionary<string, object>>(text);
                    System.Collections.ArrayList rows = doc != null && doc.ContainsKey("files")
                        ? doc["files"] as System.Collections.ArrayList : null;
                    if (doc != null && doc.ContainsKey("schema") && Convert.ToInt32(doc["schema"]) == 1
                        && string.Equals(Convert.ToString(doc.ContainsKey("entry_exe") ? doc["entry_exe"] : ""), "app/Lyria.exe", StringComparison.OrdinalIgnoreCase)
                        && rows != null && rows.Count > 0) {
                        var digests = new Dictionary<string, string>(StringComparer.OrdinalIgnoreCase);
                        var sizes = new Dictionary<string, long>(StringComparer.OrdinalIgnoreCase);
                        foreach (object rObj in rows) {
                            var row = rObj as Dictionary<string, object>;
                            if (row == null || !row.ContainsKey("path") || !row.ContainsKey("sha256")) continue;
                            try {
                                string rel = Fs.Relative(Convert.ToString(row["path"]));
                                string sha = (Convert.ToString(row["sha256"]) ?? "").ToLowerInvariant();
                                if (!IsSha256Hex(sha)) continue;
                                digests[rel] = sha;
                                if (row.ContainsKey("bytes") && row["bytes"] != null) {
                                    sizes[rel] = Convert.ToInt64(row["bytes"]);
                                }
                            } catch { }
                        }
                        string exeSha;
                        if (digests.TryGetValue("app/Lyria.exe", out exeSha)) {
                            string exeFull = Path.Combine(targetDir, "app", "Lyria.exe");
                            if (pins.HasFile(exeFull)) {
                                long expectedSize;
                                if (sizes.TryGetValue("app/Lyria.exe", out expectedSize)) {
                                    using (var fs = pins.Read(exeFull)) {
                                        if (fs.Length != expectedSize) throw new InvalidDataException("anchor length mismatch");
                                    }
                                }
                                if (string.Equals(ComputePinnedSha256(exeFull, pins), exeSha, StringComparison.OrdinalIgnoreCase)) {
                                    managed.Add("manifest.json");
                                    foreach (var kv in digests) {
                                        string full = Path.Combine(targetDir, kv.Key.Replace('/', '\\'));
                                        try {
                                            if (pins.HasFile(full) && string.Equals(ComputePinnedSha256(full, pins), kv.Value, StringComparison.OrdinalIgnoreCase)) {
                                                managed.Add(kv.Key);
                                            }
                                        } catch { }
                                    }
                                    return managed;
                                }
                            }
                        }
                    }
                } catch {
                    managed.Clear();
                }
            }

            string oldMf = Path.Combine(targetDir, "base-files.json");
            if (pins.HasFile(oldMf)) {
                try {
                    string text;
                    using (var fs = pins.Read(oldMf))
                    using (var sr = new StreamReader(fs, Encoding.UTF8)) text = sr.ReadToEnd();
                    var doc = js.Deserialize<Dictionary<string, object>>(text);
                    string ver = doc != null && doc.ContainsKey("version") ? Convert.ToString(doc["version"]) : "";
                    System.Collections.ArrayList rows = doc != null && doc.ContainsKey("files")
                        ? doc["files"] as System.Collections.ArrayList : null;
                    if (doc != null && !string.IsNullOrWhiteSpace(ver) && rows != null && rows.Count > 0) {
                        var digests = new Dictionary<string, string>(StringComparer.OrdinalIgnoreCase);
                        var sizes = new Dictionary<string, long>(StringComparer.OrdinalIgnoreCase);
                        foreach (object rObj in rows) {
                            var row = rObj as Dictionary<string, object>;
                            if (row == null || !row.ContainsKey("path") || !row.ContainsKey("sha256")) continue;
                            try {
                                string rel = Fs.Relative(Convert.ToString(row["path"]));
                                string sha = (Convert.ToString(row["sha256"]) ?? "").ToLowerInvariant();
                                if (!IsSha256Hex(sha)) continue;
                                digests[rel] = sha;
                                if (row.ContainsKey("bytes") && row["bytes"] != null) {
                                    sizes[rel] = Convert.ToInt64(row["bytes"]);
                                }
                            } catch { }
                        }
                        string anchorRel = null;
                        foreach (string cand in new[] { "v0.6.4/Lyria.exe", "app/Lyria.exe", "Lyria.exe" }) {
                            if (digests.ContainsKey(cand)) { anchorRel = cand; break; }
                        }
                        if (anchorRel != null) {
                            string exeFull = Path.Combine(targetDir, anchorRel.Replace('/', '\\'));
                            if (pins.HasFile(exeFull)) {
                                long expectedSize;
                                if (sizes.TryGetValue(anchorRel, out expectedSize)) {
                                    using (var fs = pins.Read(exeFull)) {
                                        if (fs.Length != expectedSize) throw new InvalidDataException("anchor length mismatch");
                                    }
                                }
                                if (string.Equals(ComputePinnedSha256(exeFull, pins), digests[anchorRel], StringComparison.OrdinalIgnoreCase)) {
                                    managed.Add("base-files.json");
                                    foreach (var kv in digests) {
                                        string full = Path.Combine(targetDir, kv.Key.Replace('/', '\\'));
                                        try {
                                            if (pins.HasFile(full) && string.Equals(ComputePinnedSha256(full, pins), kv.Value, StringComparison.OrdinalIgnoreCase)) {
                                                managed.Add(kv.Key);
                                            }
                                        } catch { }
                                    }
                                    return managed;
                                }
                            }
                        }
                    }
                } catch {
                    managed.Clear();
                }
            }

            throw new InvalidOperationException(
                "目标目录非空且未检测到有效可验证的 Lyria 安装身份；为防止误删或覆盖其他程序与个人文件，已拒绝在此目录安装。请选择空白目录或新建「Lyria」独立子目录。");
        }

        static void EnsureParentDirs(string root, string relPath, List<string> createdDirs, HashSet<string> knownDirs) {
            string dir = Path.GetDirectoryName(Path.Combine(root, relPath.Replace('/', '\\')));
            var toCreate = new Stack<string>();
            while (!string.IsNullOrEmpty(dir) && !dir.Equals(root, StringComparison.OrdinalIgnoreCase)) {
                if (knownDirs.Contains(dir) || Fs.Attributes(dir).HasValue) break;
                toCreate.Push(dir);
                dir = Path.GetDirectoryName(dir);
            }
            while (toCreate.Count > 0) {
                string d = toCreate.Pop();
                Fs.NewDirectory(d);
                knownDirs.Add(d);
                createdDirs.Add(d);
            }
        }

        static void PruneEmptyRetiredDirs(string installRoot, IEnumerable<string> retiredRelPaths) {
            string installFull = installRoot.TrimEnd('\\') + "\\";
            var retiredDirs = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
            foreach (string rel in retiredRelPaths) {
                string parent = Path.GetDirectoryName(rel.Replace('/', '\\'));
                while (!string.IsNullOrEmpty(parent)) {
                    retiredDirs.Add(parent);
                    parent = Path.GetDirectoryName(parent);
                }
            }
            foreach (string relDir in retiredDirs.OrderByDescending(d => d.Length)) {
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
        }

        static void InstallPayload(string exePath, string rawTargetDir, Action<int, string> progress) {
            string targetDir = Fs.Local(rawTargetDir);
            AssertSafeInstallAncestors(targetDir);
            Footer footer = ReadFooter(exePath);
            Directory.CreateDirectory(targetDir);

            HashSet<string> oldManaged;
            using (var prePins = new Pins()) {
                prePins.Hold(targetDir);
                oldManaged = VerifyExistingInstallIdentity(targetDir, prePins);
            }

            string runId = Guid.NewGuid().ToString("N").Substring(0, 12);
            string tempZip = Path.Combine(Path.GetTempPath(), "lyria-v073-setup-" + runId + ".zip");
            string stageDir = Path.Combine(targetDir, ".lyria-setup-stage-" + runId);
            string backupDir = Path.Combine(targetDir, ".lyria-setup-backup-" + runId);
            bool preserveBackupOnFailure = false;

            try {
                progress(5, "正在校验安装包完整签名（SHA-256）…");
                using (var src = new FileStream(exePath, FileMode.Open, FileAccess.Read, FileShare.Read))
                using (var dst = new FileStream(tempZip, FileMode.Create, FileAccess.Write, FileShare.None))
                using (var sha = SHA256.Create()) {
                    src.Seek(footer.Offset, SeekOrigin.Begin);
                    byte[] buf = new byte[4 * 1024 * 1024];
                    long remaining = footer.Length;
                    while (remaining > 0) {
                        int chunk = (int)Math.Min(buf.Length, remaining);
                        int read = src.Read(buf, 0, chunk);
                        if (read <= 0) throw new EndOfStreamException("安装包文件提前结束。");
                        sha.TransformBlock(buf, 0, read, null, 0);
                        dst.Write(buf, 0, read);
                        remaining -= read;
                        int pct = 5 + (int)(32.0 * (footer.Length - remaining) / footer.Length);
                        progress(pct, "正在校验并提取安装包数据…");
                    }
                    sha.TransformFinalBlock(new byte[0], 0, 0);
                    byte[] actual = sha.Hash;
                    for (int i = 0; i < 32; i++) {
                        if (actual[i] != footer.Sha256[i]) throw new InvalidDataException("安装包 SHA-256 校验失败，请重新下载安装程序。");
                    }
                }

                // Stage full extraction before modifying any existing file in targetDir
                Fs.NewDirectory(stageDir);
                string stageFull = stageDir.TrimEnd('\\') + "\\";
                string targetFull = Path.GetFullPath(targetDir).TrimEnd('\\', '/') + Path.DirectorySeparatorChar;
                var stagedFiles = new Dictionary<string, string>(StringComparer.OrdinalIgnoreCase);

                using (var za = ZipFile.OpenRead(tempZip)) {
                    int total = za.Entries.Count;
                    int done = 0;
                    foreach (var entry in za.Entries) {
                        done++;
                        if (string.IsNullOrEmpty(entry.Name)) continue;
                        string rel = Fs.Relative(entry.FullName);
                        string stageOut = Path.GetFullPath(Path.Combine(stageDir, rel.Replace('/', Path.DirectorySeparatorChar)));
                        if (!stageOut.StartsWith(stageFull, StringComparison.OrdinalIgnoreCase)) {
                            throw new InvalidDataException("检测到非法安装路径: " + entry.FullName);
                        }
                        Directory.CreateDirectory(Path.GetDirectoryName(stageOut));
                        entry.ExtractToFile(stageOut, true);
                        stagedFiles[rel] = stageOut;
                        if (done % 300 == 0 || done == total) {
                            int pct = 38 + (int)(44.0 * done / Math.Max(1, total));
                            progress(pct, string.Format("正在解压暂存组件 ({0}/{1})：{2}", done, total, entry.Name));
                        }
                    }
                }

                var toBackupRel = new HashSet<string>(stagedFiles.Keys, StringComparer.OrdinalIgnoreCase);
                var retiredFiles = new List<string>();
                foreach (string oldRel in oldManaged) {
                    if (!stagedFiles.ContainsKey(oldRel)) {
                        toBackupRel.Add(oldRel);
                        retiredFiles.Add(oldRel);
                    }
                }

                progress(84, "正在检查目标路径并执行原子切换…");
                var knownDirs = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
                using (var pins = new Pins()) {
                    pins.Hold(targetDir);
                    foreach (string rel in toBackupRel) {
                        string dst = Path.Combine(targetDir, rel.Replace('/', '\\'));
                        string cur = Path.GetDirectoryName(dst);
                        while (!string.IsNullOrEmpty(cur) && !cur.Equals(targetDir, StringComparison.OrdinalIgnoreCase) && !Fs.Attributes(cur).HasValue) {
                            cur = Path.GetDirectoryName(cur);
                        }
                        if (!string.IsNullOrEmpty(cur)) pins.Hold(cur);
                        uint? existingAttr = Fs.Attributes(dst);
                        if (existingAttr.HasValue && ((existingAttr.Value & 0x400) != 0 || (existingAttr.Value & 0x10) != 0)) {
                            throw new IOException("拒绝覆盖符号链接或目录冲突路径: " + rel);
                        }
                    }
                }

                Fs.NewDirectory(backupDir);
                var movedBackups = new List<KeyValuePair<string, string>>();
                var installedFiles = new List<string>();
                var createdDirs = new List<string>();

                try {
                    foreach (string rel in toBackupRel.OrderBy(x => x, StringComparer.OrdinalIgnoreCase)) {
                        string orig = Path.GetFullPath(Path.Combine(targetDir, rel.Replace('/', '\\')));
                        if (!orig.StartsWith(targetFull, StringComparison.OrdinalIgnoreCase)) {
                            throw new InvalidDataException("路径越界: " + rel);
                        }
                        if (Fs.Attributes(orig).HasValue) {
                            string bak = Path.Combine(backupDir, rel.Replace('/', '\\'));
                            Directory.CreateDirectory(Path.GetDirectoryName(bak));
                            File.Move(orig, bak);
                            movedBackups.Add(new KeyValuePair<string, string>(orig, bak));
                        }
                    }
                    int totalCommit = stagedFiles.Count;
                    int committed = 0;
                    foreach (var kv in stagedFiles) {
                        committed++;
                        string dest = Path.GetFullPath(Path.Combine(targetDir, kv.Key.Replace('/', '\\')));
                        EnsureParentDirs(targetDir, kv.Key, createdDirs, knownDirs);
                        File.Move(kv.Value, dest);
                        installedFiles.Add(dest);
                        if (committed % 500 == 0 || committed == totalCommit) {
                            int pct = 86 + (int)(10.0 * committed / Math.Max(1, totalCommit));
                            progress(pct, string.Format("正在提交安装文件 ({0}/{1})…", committed, totalCommit));
                        }
                    }
                } catch (Exception commitEx) {
                    progress(92, "安装切换出现异常，正在回滚至安装前状态…");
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
                            "安装失败且有 {0} 个旧文件未自动恢复，已保留完整恢复备份目录：{1}（原错误：{2}）",
                            Math.Max(1, rollbackFailures), backupDir, commitEx.Message), commitEx);
                    }
                    throw;
                }

                if (retiredFiles.Count > 0) {
                    progress(97, "正在清理已退役的旧版空目录…");
                    PruneEmptyRetiredDirs(targetDir, retiredFiles);
                }

                progress(100, "Lyria v0.7.3 测试版安装完成！");
            } finally {
                try { if (File.Exists(tempZip)) File.Delete(tempZip); } catch { }
                try { if (Directory.Exists(stageDir)) Directory.Delete(stageDir, true); } catch { }
                if (!preserveBackupOnFailure) {
                    try { if (Directory.Exists(backupDir)) Directory.Delete(backupDir, true); } catch { }
                }
            }
        }

        static bool IsAdministrator() {
            using (var id = WindowsIdentity.GetCurrent()) {
                return new WindowsPrincipal(id).IsInRole(WindowsBuiltInRole.Administrator);
            }
        }

        static void RegisterUninstall(string targetDir, string registrySubkey) {
            string cleanDir = Fs.Local(targetDir);
            string exePath = Path.Combine(cleanDir, "app", "Lyria.exe");
            string subkey = !string.IsNullOrWhiteSpace(registrySubkey)
                ? registrySubkey
                : @"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\LyriaStudio";
            RegistryHive hive = (!string.IsNullOrWhiteSpace(registrySubkey) || !IsAdministrator())
                ? RegistryHive.CurrentUser : RegistryHive.LocalMachine;
            try {
                using (var baseKey = RegistryKey.OpenBaseKey(hive, RegistryView.Registry64))
                using (var key = baseKey.CreateSubKey(subkey, true)) {
                    if (key == null) return;
                    key.SetValue("DisplayName", "Lyria STUDIO v0.7.3 测试版");
                    key.SetValue("DisplayVersion", "0.7.3");
                    key.SetValue("Publisher", "Lyria STUDIO");
                    key.SetValue("InstallLocation", cleanDir);
                    key.SetValue("DisplayIcon", exePath + ",0");
                }
            } catch { }
        }

        static void CreateDesktopShortcut(string exeTarget) {
            string desktop = Environment.GetFolderPath(Environment.SpecialFolder.DesktopDirectory);
            string lnk = Path.Combine(desktop, "Lyria v0.7.3 测试版.lnk");
            string script = Path.Combine(Path.GetTempPath(), "lyria-shortcut-" + Guid.NewGuid().ToString("N") + ".ps1");
            try {
                File.WriteAllText(script,
                    "$ws = New-Object -ComObject WScript.Shell\r\n" +
                    "$s = $ws.CreateShortcut('" + lnk.Replace("'", "''") + "')\r\n" +
                    "$s.TargetPath = '" + exeTarget.Replace("'", "''") + "'\r\n" +
                    "$s.WorkingDirectory = '" + Path.GetDirectoryName(exeTarget).Replace("'", "''") + "'\r\n" +
                    "$s.IconLocation = '" + exeTarget.Replace("'", "''") + ",0'\r\n" +
                    "$s.Save()\r\n",
                    new UTF8Encoding(true));
                var psi = new ProcessStartInfo("powershell.exe", "-NoProfile -ExecutionPolicy Bypass -File \"" + script + "\"") {
                    CreateNoWindow = true,
                    UseShellExecute = false
                };
                using (var p = Process.Start(psi)) { p.WaitForExit(8000); }
            } catch { }
            finally {
                try { if (File.Exists(script)) File.Delete(script); } catch { }
            }
        }

        class SetupForm : Form {
            private readonly TextBox pathBox;
            private readonly CheckBox shortcutBox;
            private readonly CheckBox launchBox;
            private readonly ProgressBar bar;
            private readonly Label statusLabel;
            private readonly Button installBtn;
            private readonly Button browseBtn;
            private bool installing = false;

            public SetupForm() {
                Text = "Lyria v0.7.3 测试版安装向导";
                Width = 600;
                Height = 360;
                FormBorderStyle = FormBorderStyle.FixedDialog;
                MaximizeBox = false;
                StartPosition = FormStartPosition.CenterScreen;
                BackColor = Color.FromArgb(249, 247, 252);
                Font = new Font("Microsoft YaHei UI", 9.5f);
                try { Icon = Icon.ExtractAssociatedIcon(Application.ExecutablePath); } catch { }

                var title = new Label {
                    Text = "Lyria v0.7.3 测试版 · Moonlit Lilac",
                    Location = new Point(24, 20),
                    AutoSize = true,
                    Font = new Font("Microsoft YaHei UI", 14f, FontStyle.Bold),
                    ForeColor = Color.FromArgb(46, 36, 61)
                };
                var sub = new Label {
                    Text = "独立悬浮视频窗 · AE+PR+Aegisub 快捷键 · 0.25x~2x 倍速 · 无损 ASS 卡拉 OK",
                    Location = new Point(24, 52),
                    Size = new Size(536, 22),
                    ForeColor = Color.FromArgb(108, 96, 123)
                };

                var pathLabel = new Label {
                    Text = "安装目录（支持原子暂存覆盖升级，自动清理退役文件并保留用户配置）：",
                    Location = new Point(24, 92),
                    AutoSize = true,
                    ForeColor = Color.FromArgb(46, 36, 61)
                };
                string defaultDir = Path.Combine(
                    Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
                    "Programs", "Lyria");
                pathBox = new TextBox {
                    Text = defaultDir,
                    Location = new Point(24, 118),
                    Size = new Size(442, 26)
                };
                browseBtn = new Button {
                    Text = "浏览…",
                    Location = new Point(474, 116),
                    Size = new Size(86, 28)
                };
                browseBtn.Click += (s, e) => {
                    using (var fbd = new FolderBrowserDialog { SelectedPath = pathBox.Text }) {
                        if (fbd.ShowDialog(this) == DialogResult.OK) {
                            string picked = fbd.SelectedPath;
                            try {
                                if (Directory.Exists(picked)
                                    && Directory.EnumerateFileSystemEntries(picked).Any()
                                    && !File.Exists(Path.Combine(picked, "manifest.json"))
                                    && !File.Exists(Path.Combine(picked, "base-files.json"))) {
                                    picked = Path.Combine(picked, "Lyria");
                                }
                            } catch { }
                            pathBox.Text = picked;
                        }
                    }
                };

                shortcutBox = new CheckBox {
                    Text = "创建桌面快捷方式（Lyria v0.7.3 测试版）",
                    Checked = true,
                    Location = new Point(24, 158),
                    AutoSize = true
                };
                launchBox = new CheckBox {
                    Text = "安装完成后立即启动 Lyria",
                    Checked = true,
                    Location = new Point(24, 184),
                    AutoSize = true
                };

                bar = new ProgressBar {
                    Location = new Point(24, 224),
                    Size = new Size(536, 20),
                    Minimum = 0,
                    Maximum = 100
                };
                statusLabel = new Label {
                    Text = "准备就绪。点击「开始安装」将自动校验并安装全部组件。",
                    Location = new Point(24, 250),
                    Size = new Size(536, 22),
                    ForeColor = Color.FromArgb(98, 64, 141)
                };

                installBtn = new Button {
                    Text = "开始安装",
                    Location = new Point(448, 282),
                    Size = new Size(112, 32),
                    BackColor = Color.FromArgb(98, 64, 141),
                    ForeColor = Color.White,
                    FlatStyle = FlatStyle.Flat
                };
                installBtn.Click += async (s, e) => {
                    if (installing) return;
                    installing = true;
                    installBtn.Enabled = false;
                    browseBtn.Enabled = false;
                    pathBox.ReadOnly = true;
                    string target = pathBox.Text.Trim();
                    bool mkShortcut = shortcutBox.Checked;
                    bool launch = launchBox.Checked;
                    try {
                        await Task.Run(() => InstallPayload(Application.ExecutablePath, target, (pct, msg) => {
                            BeginInvoke((Action)(() => {
                                bar.Value = Math.Max(0, Math.Min(100, pct));
                                statusLabel.Text = msg;
                            }));
                        }));
                        RegisterUninstall(target, null);
                        string exeTarget = Path.Combine(target, "app", "Lyria.exe");
                        if (mkShortcut && File.Exists(exeTarget)) CreateDesktopShortcut(exeTarget);
                        MessageBox.Show(this, "Lyria v0.7.3 测试版安装完成！", "安装完成", MessageBoxButtons.OK, MessageBoxIcon.Information);
                        if (launch && File.Exists(exeTarget)) {
                            StartProcessDeElevated(exeTarget, Path.GetDirectoryName(exeTarget));
                        }
                        Close();
                    } catch (Exception ex) {
                        installing = false;
                        installBtn.Enabled = true;
                        browseBtn.Enabled = true;
                        pathBox.ReadOnly = false;
                        MessageBox.Show(this, "安装失败：" + ex.Message, "错误", MessageBoxButtons.OK, MessageBoxIcon.Error);
                    }
                };

                Controls.AddRange(new Control[] { title, sub, pathLabel, pathBox, browseBtn, shortcutBox, launchBox, bar, statusLabel, installBtn });
            }
        }

        [STAThread]
        static int Main(string[] args) {
            bool silent = false;
            bool register = false;
            string silentDir = null;
            string regSubkey = null;
            for (int i = 0; i < args.Length; i++) {
                if (args[i] == "--silent") silent = true;
                else if (args[i] == "--register") register = true;
                else if (args[i] == "--dir" && i + 1 < args.Length) silentDir = args[++i];
                else if (args[i] == "--registry-subkey" && i + 1 < args.Length) regSubkey = args[++i];
            }
            if (silent) {
                if (string.IsNullOrWhiteSpace(silentDir)) {
                    Console.Error.WriteLine("Missing --dir for --silent");
                    return 2;
                }
                InstallPayload(Application.ExecutablePath, silentDir, (p, m) => Console.WriteLine(p + "% " + m));
                if (register || !string.IsNullOrWhiteSpace(regSubkey)) {
                    RegisterUninstall(silentDir, regSubkey);
                }
                return 0;
            }
            Application.EnableVisualStyles();
            Application.SetCompatibleTextRenderingDefault(false);
            Application.Run(new SetupForm());
            return 0;
        }
    }
}
