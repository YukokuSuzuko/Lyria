using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.IO.Compression;
using System.Linq;
using System.Security.Cryptography;
using System.Security.Principal;
using System.Text;
using System.Threading.Tasks;
using System.Web.Script.Serialization;
using System.Windows.Forms;
using Microsoft.Win32;

[assembly: System.Reflection.AssemblyProduct("Lyria STUDIO")]
[assembly: System.Reflection.AssemblyTitle("Lyria v0.7.1 测试版安装程序")]
[assembly: System.Reflection.AssemblyVersion("0.7.1.0")]
[assembly: System.Reflection.AssemblyFileVersion("0.7.1.0")]
[assembly: System.Reflection.AssemblyInformationalVersion("v0.7.1 测试版")]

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

        static Footer ReadFooter(string exePath) {
            using (var fs = new FileStream(exePath, FileMode.Open, FileAccess.Read, FileShare.Read)) {
                if (fs.Length < 64) throw new InvalidDataException("安装包结构不完整。");
                fs.Seek(-64, SeekOrigin.End);
                using (var br = new BinaryReader(fs, Encoding.UTF8, true)) {
                    byte[] magic = br.ReadBytes(16);
                    for (int i = 0; i < 16; i++) {
                        if (magic[i] != Magic[i]) throw new InvalidDataException("未检测到有效的 Lyria v0.7.1 安装载荷头。");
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

        static HashSet<string> ReadManagedPaths(string targetDir, Pins pins) {
            var paths = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
            var js = new JavaScriptSerializer { MaxJsonLength = 64 * 1024 * 1024 };
            foreach (string name in new[] { "manifest.json", "base-files.json" }) {
                string full = Path.Combine(targetDir, name);
                if (!pins.HasFile(full)) continue;
                if (name == "base-files.json") paths.Add("base-files.json");
                try {
                    string text;
                    using (var fs = pins.Read(full))
                    using (var sr = new StreamReader(fs, Encoding.UTF8)) text = sr.ReadToEnd();
                    var doc = js.Deserialize<Dictionary<string, object>>(text);
                    var rows = doc != null && doc.ContainsKey("files") ? doc["files"] as System.Collections.ArrayList : null;
                    if (rows != null) {
                        foreach (object rowObj in rows) {
                            var row = rowObj as Dictionary<string, object>;
                            if (row != null && row.ContainsKey("path")) {
                                try { paths.Add(Fs.Relative(Convert.ToString(row["path"]))); } catch { }
                            }
                        }
                    }
                } catch { }
            }
            return paths;
        }

        static void CleanupRetiredManagedFiles(string installRoot, HashSet<string> oldManaged, HashSet<string> newManaged) {
            string installFull = installRoot.TrimEnd('\\') + "\\";
            var retiredDirs = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
            foreach (string rel in oldManaged) {
                if (newManaged.Contains(rel)) continue;
                string full = Path.GetFullPath(Path.Combine(installRoot, rel.Replace('/', '\\')));
                if (!full.StartsWith(installFull, StringComparison.OrdinalIgnoreCase)) continue;
                try {
                    uint? attr = Fs.Attributes(full);
                    if (attr.HasValue && (attr.Value & 0x400) == 0 && (attr.Value & 0x10) == 0) {
                        File.Delete(full);
                    }
                    string parent = Path.GetDirectoryName(rel.Replace('/', '\\'));
                    while (!string.IsNullOrEmpty(parent)) {
                        retiredDirs.Add(parent);
                        parent = Path.GetDirectoryName(parent);
                    }
                } catch { }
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
            Footer footer = ReadFooter(exePath);
            Directory.CreateDirectory(targetDir);

            HashSet<string> oldManaged;
            using (var prePins = new Pins()) {
                prePins.Hold(targetDir);
                oldManaged = ReadManagedPaths(targetDir, prePins);
            }

            string tempZip = Path.Combine(Path.GetTempPath(), "lyria-v070-setup-" + Guid.NewGuid().ToString("N") + ".zip");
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
                        int pct = 5 + (int)(35.0 * (footer.Length - remaining) / footer.Length);
                        progress(pct, "正在校验并提取安装包数据…");
                    }
                    sha.TransformFinalBlock(new byte[0], 0, 0);
                    byte[] actual = sha.Hash;
                    for (int i = 0; i < 32; i++) {
                        if (actual[i] != footer.Sha256[i]) throw new InvalidDataException("安装包 SHA-256 校验失败，请重新下载安装程序。");
                    }
                }

                string targetFull = Path.GetFullPath(targetDir).TrimEnd('\\', '/') + Path.DirectorySeparatorChar;
                var newManaged = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
                using (var za = ZipFile.OpenRead(tempZip)) {
                    int total = za.Entries.Count;
                    int done = 0;
                    foreach (var entry in za.Entries) {
                        done++;
                        if (string.IsNullOrEmpty(entry.Name)) continue;
                        string rel = Fs.Relative(entry.FullName);
                        newManaged.Add(rel);
                        string outPath = Path.GetFullPath(Path.Combine(targetDir, rel.Replace('/', Path.DirectorySeparatorChar)));
                        if (!outPath.StartsWith(targetFull, StringComparison.OrdinalIgnoreCase)) {
                            throw new InvalidDataException("检测到非法安装路径: " + entry.FullName);
                        }
                        uint? existingAttr = Fs.Attributes(outPath);
                        if (existingAttr.HasValue && (existingAttr.Value & 0x400) != 0) {
                            throw new IOException("拒绝写入符号链接路径: " + rel);
                        }
                        Directory.CreateDirectory(Path.GetDirectoryName(outPath));
                        entry.ExtractToFile(outPath, true);
                        if (done % 300 == 0 || done == total) {
                            int pct = 40 + (int)(54.0 * done / Math.Max(1, total));
                            progress(pct, string.Format("正在安装组件 ({0}/{1})：{2}", done, total, entry.Name));
                        }
                    }
                }

                if (oldManaged.Count > 0) {
                    progress(96, "正在清理已退役的旧版受管文件…");
                    CleanupRetiredManagedFiles(targetDir, oldManaged, newManaged);
                }

                progress(100, "Lyria v0.7.1 测试版安装完成！");
            } finally {
                try { if (File.Exists(tempZip)) File.Delete(tempZip); } catch { }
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
                    key.SetValue("DisplayName", "Lyria STUDIO v0.7.1 测试版");
                    key.SetValue("DisplayVersion", "0.7.1");
                    key.SetValue("Publisher", "Lyria STUDIO");
                    key.SetValue("InstallLocation", cleanDir);
                    key.SetValue("DisplayIcon", exePath + ",0");
                }
            } catch { }
        }

        static void CreateDesktopShortcut(string exeTarget) {
            string desktop = Environment.GetFolderPath(Environment.SpecialFolder.DesktopDirectory);
            string lnk = Path.Combine(desktop, "Lyria v0.7.1 测试版.lnk");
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
                Text = "Lyria v0.7.1 测试版安装向导";
                Width = 600;
                Height = 360;
                FormBorderStyle = FormBorderStyle.FixedDialog;
                MaximizeBox = false;
                StartPosition = FormStartPosition.CenterScreen;
                BackColor = Color.FromArgb(249, 247, 252);
                Font = new Font("Microsoft YaHei UI", 9.5f);
                try { Icon = Icon.ExtractAssociatedIcon(Application.ExecutablePath); } catch { }

                var title = new Label {
                    Text = "Lyria v0.7.1 测试版 · Moonlit Lilac",
                    Location = new Point(24, 20),
                    AutoSize = true,
                    Font = new Font("Microsoft YaHei UI", 14f, FontStyle.Bold),
                    ForeColor = Color.FromArgb(46, 36, 61)
                };
                var sub = new Label {
                    Text = "逐字卡拉 OK · 多通道彩字 OCR · 1080p+ 高清渲染 · 原地增量更新",
                    Location = new Point(24, 52),
                    Size = new Size(536, 22),
                    ForeColor = Color.FromArgb(108, 96, 123)
                };

                var pathLabel = new Label {
                    Text = "安装目录（支持直接覆盖升级，自动清理旧版退役文件并保留用户配置）：",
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
                        if (fbd.ShowDialog(this) == DialogResult.OK) pathBox.Text = fbd.SelectedPath;
                    }
                };

                shortcutBox = new CheckBox {
                    Text = "创建桌面快捷方式（Lyria v0.7.1 测试版）",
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
                        MessageBox.Show(this, "Lyria v0.7.1 测试版安装完成！", "安装完成", MessageBoxButtons.OK, MessageBoxIcon.Information);
                        if (launch && File.Exists(exeTarget)) {
                            Process.Start(new ProcessStartInfo(exeTarget) { WorkingDirectory = Path.GetDirectoryName(exeTarget) });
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
