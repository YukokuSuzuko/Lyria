
using System;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.IO.Compression;
using System.Security.Cryptography;
using System.Text;
using System.Threading.Tasks;
using System.Windows.Forms;

[assembly: System.Reflection.AssemblyProduct("Lyria STUDIO")]
[assembly: System.Reflection.AssemblyTitle("Lyria v0.6.4 测试版安装程序")]
[assembly: System.Reflection.AssemblyVersion("0.6.4.0")]
[assembly: System.Reflection.AssemblyFileVersion("0.6.4.0")]
[assembly: System.Reflection.AssemblyInformationalVersion("v0.6.4 测试版")]

namespace LyriaSetup {
    static class Program {
        private static readonly byte[] Magic = Encoding.ASCII.GetBytes("LYRIA064SETUP").Length == 13
            ? new byte[] {
                (byte)'L',(byte)'Y',(byte)'R',(byte)'I',(byte)'A',(byte)'0',(byte)'6',(byte)'4',(byte)'S',(byte)'E',(byte)'T',(byte)'U',(byte)'P', 0, 0, 0
            } : new byte[16];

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
                        if (magic[i] != Magic[i]) throw new InvalidDataException("未检测到有效的 Lyria 安装载荷头。");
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

        static void InstallPayload(string exePath, string targetDir, Action<int, string> progress) {
            Footer footer = ReadFooter(exePath);
            Directory.CreateDirectory(targetDir);
            string tempZip = Path.Combine(Path.GetTempPath(), "lyria-v064-setup-" + Guid.NewGuid().ToString("N") + ".zip");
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
                using (var za = ZipFile.OpenRead(tempZip)) {
                    int total = za.Entries.Count;
                    int done = 0;
                    foreach (var entry in za.Entries) {
                        done++;
                        if (string.IsNullOrEmpty(entry.Name)) continue;
                        string rel = entry.FullName.Replace('/', Path.DirectorySeparatorChar);
                        string outPath = Path.GetFullPath(Path.Combine(targetDir, rel));
                        if (!outPath.StartsWith(targetFull, StringComparison.OrdinalIgnoreCase)) {
                            throw new InvalidDataException("检测到非法安装路径: " + entry.FullName);
                        }
                        Directory.CreateDirectory(Path.GetDirectoryName(outPath));
                        entry.ExtractToFile(outPath, true);
                        if (done % 300 == 0 || done == total) {
                            int pct = 40 + (int)(58.0 * done / Math.Max(1, total));
                            progress(pct, string.Format("正在安装组件 ({0}/{1})：{2}", done, total, entry.Name));
                        }
                    }
                }
                progress(100, "Lyria v0.6.4 测试版安装完成！");
            } finally {
                try { if (File.Exists(tempZip)) File.Delete(tempZip); } catch { }
            }
        }

        static void CreateDesktopShortcut(string exeTarget) {
            string desktop = Environment.GetFolderPath(Environment.SpecialFolder.DesktopDirectory);
            string lnk = Path.Combine(desktop, "Lyria v0.6.4 测试版.lnk");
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
                Text = "Lyria v0.6.4 测试版安装向导";
                Width = 600;
                Height = 360;
                FormBorderStyle = FormBorderStyle.FixedDialog;
                MaximizeBox = false;
                StartPosition = FormStartPosition.CenterScreen;
                BackColor = Color.FromArgb(249, 247, 252);
                Font = new Font("Microsoft YaHei UI", 9.5f);
                try { Icon = Icon.ExtractAssociatedIcon(Application.ExecutablePath); } catch { }

                var title = new Label {
                    Text = "Lyria v0.6.4 测试版 · Moonlit Lilac",
                    Location = new Point(24, 20),
                    AutoSize = true,
                    Font = new Font("Microsoft YaHei UI", 14f, FontStyle.Bold),
                    ForeColor = Color.FromArgb(46, 36, 61)
                };
                var sub = new Label {
                    Text = "自动打轴 · 读音核对 · 官方更新检查",
                    Location = new Point(24, 52),
                    Size = new Size(536, 22),
                    ForeColor = Color.FromArgb(108, 96, 123)
                };

                var pathLabel = new Label {
                    Text = "安装目录（推荐保留在空间充足的盘符，无需管理员权限）：",
                    Location = new Point(24, 92),
                    AutoSize = true,
                    ForeColor = Color.FromArgb(46, 36, 61)
                };
                string defaultDir = Path.Combine(
                    Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
                    "Programs", "Lyria-v0.6.4-Beta");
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
                    Text = "创建桌面快捷方式（Lyria v0.6.4 测试版）",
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
                    Text = "准备就绪。点击「开始安装」将自动校验并释放全部文件。",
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
                        string exeTarget = Path.Combine(target, "v0.6.4", "Lyria.exe");
                        if (mkShortcut && File.Exists(exeTarget)) CreateDesktopShortcut(exeTarget);
                        MessageBox.Show(this, "Lyria v0.6.4 测试版安装完成！", "安装完成", MessageBoxButtons.OK, MessageBoxIcon.Information);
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
            string silentDir = null;
            for (int i = 0; i < args.Length; i++) {
                if (args[i] == "--silent") silent = true;
                else if (args[i] == "--dir" && i + 1 < args.Length) silentDir = args[++i];
            }
            if (silent) {
                if (string.IsNullOrWhiteSpace(silentDir)) {
                    Console.Error.WriteLine("Missing --dir for --silent");
                    return 2;
                }
                InstallPayload(Application.ExecutablePath, silentDir, (p, m) => Console.WriteLine(p + "% " + m));
                return 0;
            }
            Application.EnableVisualStyles();
            Application.SetCompatibleTextRenderingDefault(false);
            Application.Run(new SetupForm());
            return 0;
        }
    }
}
