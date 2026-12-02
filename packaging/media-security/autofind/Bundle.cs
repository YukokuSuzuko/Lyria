using System;
using System.Collections.Generic;
using System.IO;
using System.IO.Compression;
using System.Linq;
using System.Reflection;
using System.Security.Cryptography;
using System.Text;
using System.Threading;

internal sealed class Item {
    public readonly long Size;
    public readonly string Hash;
    public Item(string size,string hash) {
        if (!Int64.TryParse(size,out Size)||Size<0||!Bundle.IsHash(hash)) throw new InvalidDataException("文件索引无效。");
        Hash=hash;
    }
}
internal sealed class BaseVersion {
    public string Tag,Manifest,Exe;
    public Dictionary<string,Item> Rows;
}
internal sealed class Bundle : IDisposable {
    public readonly Dictionary<string,Item> Target=new Dictionary<string,Item>(StringComparer.OrdinalIgnoreCase);
    public readonly List<BaseVersion> Versions=new List<BaseVersion>();
    public readonly Dictionary<string,Item> PublicOnly=new Dictionary<string,Item>(StringComparer.OrdinalIgnoreCase);
    readonly Dictionary<string,ZipArchiveEntry> blobs=new Dictionary<string,ZipArchiveEntry>(StringComparer.Ordinal);
    readonly Stream resource;
    readonly ZipArchive archive;
    static readonly byte[] Magic=Encoding.ASCII.GetBytes("LYRIA-DELTA-1.0!");
    public static bool IsHash(string h) {
        return h!=null && h.Length==64 && h.All(c=>(c>='0'&&c<='9')||(c>='a'&&c<='f'));
    }
    static string Hex(byte[] b) {return BitConverter.ToString(b).Replace("-","").ToLowerInvariant();}
    public static string Hash(Stream s) {using(var sha=new SHA256Cng()) return Hex(sha.ComputeHash(s));}
    public static bool Matches(Stream s,Item expected) {return s.Length==expected.Size && Hash(s)==expected.Hash;}
    static void Require(bool ok) {if (!ok) throw new InvalidDataException("通用包完整性校验失败。");}
    static void CheckWholeFile() {
        using (var pins=new Pins())
        using (var f=pins.Read(Fs.Local(Assembly.GetExecutingAssembly().Location))) {
            Require(f.Length>4096+Magic.Length+32);
            f.Position=f.Length-Magic.Length-32;
            using (var br=new BinaryReader(f,Encoding.UTF8,true)) {
                Require(br.ReadBytes(Magic.Length).SequenceEqual(Magic));
                var wanted=br.ReadBytes(32);f.Position=0;
                using (var sha=new SHA256Cng()) {
                    byte[] block=new byte[1024*512];long left=f.Length-32;
                    while(left>0) {
                        int n=f.Read(block,0,(int)Math.Min(block.Length,left));Require(n>0);
                        sha.TransformBlock(block,0,n,block,0);left-=n;
                    }
                    sha.TransformFinalBlock(block,0,0);Require(sha.Hash.SequenceEqual(wanted));
                }
            }
        }
    }
    public Bundle(CancellationToken stop) {
        CheckWholeFile();
        resource=Assembly.GetExecutingAssembly().GetManifestResourceStream("Lyria.Bundle");
        try {
            Require(resource!=null && Hash(resource)==Identity.Bundle);resource.Position=0;
            archive=new ZipArchive(resource,ZipArchiveMode.Read,true);
            var index=archive.GetEntry("index.tsv");Require(index!=null&&index.Length<16*1024*1024);
            var required=new HashSet<string>(StringComparer.Ordinal);
            using (var reader=new StreamReader(index.Open(),new UTF8Encoding(false,true))) {
                Require(reader.ReadLine()=="LYRIA/1");
                BaseVersion current=null;
                string line;
                while ((line=reader.ReadLine())!=null) {
                    string[] f=line.Split('\t');
                    switch(f[0]) {
                    case "T":
                        Require(f.Length==4 && current==null);
                        Target.Add(Fs.Relative(f[1]),new Item(f[2],f[3]));break;
                    case "B":
                        Require(f.Length==4 && IsHash(f[2]) && IsHash(f[3]) && new[]{"0.33","0.3.4","0.6.1"}.Contains(f[1]));
                        current=new BaseVersion{Tag=f[1],Manifest=f[2],Exe=f[3],Rows=new Dictionary<string,Item>(Target,StringComparer.OrdinalIgnoreCase)};
                        Versions.Add(current);break;
                    case "D":
                        Require(f.Length==2 && current!=null && current.Rows.Remove(Fs.Relative(f[1])));break;
                    case "O":
                        Require(f.Length==4&&current!=null);current.Rows[Fs.Relative(f[1])]=new Item(f[2],f[3]);break;
                    case "P":
                        Require(f.Length==4);PublicOnly.Add(Fs.Relative(f[1]),new Item(f[2],f[3]));break;
                    case "Z":
                        Require(f.Length==2 && IsHash(f[1]) && required.Add(f[1]));break;
                    default:throw new InvalidDataException("通用包索引格式无效。");
                    }
                }
            }
            Require(Target.Count==Identity.FileCount && Target["base-files.json"].Hash==Identity.Manifest && Versions.Count==3 && Versions.Select(v=>v.Tag).Distinct().Count()==3 && PublicOnly.Count==23);
            foreach (var e in archive.Entries) {
                stop.ThrowIfCancellationRequested();
                if (e==index) continue;
                Require(e.FullName.StartsWith("data/",StringComparison.Ordinal) && required.Remove(e.FullName.Substring(5)));
                string hash=e.FullName.Substring(5);
                using (var stream=e.Open()) Require(Hash(stream)==hash);
                blobs.Add(hash,e);
            }
            Require(required.Count==0);
        } catch {Dispose();throw;}
    }
    public Stream Open(string hash) {return blobs[hash].Open();}
    public void Dispose() {if(archive!=null)archive.Dispose();if(resource!=null)resource.Dispose();}
}

internal sealed class Installation {
    const string App="v0.6.4/";
    public string Root, AppDir;
    public BaseVersion Version;
    public readonly Dictionary<string,string> ByHash=new Dictionary<string,string>();
    public string PathFor(string key) {
        return key.StartsWith(App,StringComparison.OrdinalIgnoreCase)
            ?Path.Combine(AppDir,key.Substring(App.Length).Replace('/','\\')):Path.Combine(Root,key.Replace('/','\\'));
    }
    static bool IsDir(uint? flags) {return flags.HasValue&&(flags.Value&16)!=0;}
    static Installation IdentifyProgram(string root,string folder,Bundle bundle,Pins pins) {
        string file=Path.Combine(folder,"Lyria.exe");
        pins.Hold(folder);
        if (!Fs.Attributes(file).HasValue) return null;
        string digest;
        using(var input=pins.Read(file)) {
            if(!bundle.Versions.Any(v=>v.Rows["v0.6.4/Lyria.exe"].Size==input.Length))return null;
            digest=Bundle.Hash(input);
        }
        BaseVersion version=bundle.Versions.SingleOrDefault(v=>v.Exe==digest);
        return version==null?null:new Installation{Root=root,AppDir=folder,Version=version};
    }
    public static Installation AtProgramDirectory(string folder,Bundle bundle,Pins pins) {
        string parent=Path.GetDirectoryName(folder);
        if(parent==null)return null;
        string root=IsDir(Fs.Attributes(Path.Combine(folder,"shared-runtime")))?folder:parent;
        return IdentifyProgram(root,folder,bundle,pins);
    }
    public bool HasReleaseLayout(Pins pins) {
        foreach(string key in new[]{"extension-catalog.json","v0.6.4/_internal/shared-runtime-reference.json"}) {
            string file=PathFor(key);
            if(!pins.HasFile(file))return false;
            using(var stream=pins.Read(file))if(!Bundle.Matches(stream,Version.Rows[key]))return false;
        }
        return true;
    }
    public static Installation Find(string selected,Bundle bundle,Pins pins) {
        string dir=Fs.Local(selected);pins.Hold(dir);
        if(Path.GetDirectoryName(dir)==null) throw new IOException("请选择旧版安装目录或含 Lyria.exe 的版本目录。");
        var found=new List<Installation>();
        if(Fs.Attributes(Path.Combine(dir,"Lyria.exe")).HasValue) {
            var match=AtProgramDirectory(dir,bundle,pins);if(match!=null)found.Add(match);
        } else {
            foreach (string child in Directory.GetDirectories(dir)) {
                uint? flags=Fs.Attributes(child);
                if(!IsDir(flags)||(flags.Value&0x400)!=0) continue;
                if(!Fs.Attributes(Path.Combine(child,"Lyria.exe")).HasValue) continue;
                var match=IdentifyProgram(dir,child,bundle,pins);if(match!=null)found.Add(match);
            }
        }
        if(found.Count==0)throw new IOException("所选目录的实际程序无法匹配受支持的本地旧版。");
        if(found.Count>1)throw new IOException("该位置有多个已知程序。请选择其中实际含 Lyria.exe 的目录。");
        return found[0];
    }
    public void Verify(Bundle bundle,Pins pins,Action<int,string> progress,CancellationToken stop,bool rememberFiles=true) {
        if(Version.Tag=="0.3.4") {
            foreach(var row in bundle.PublicOnly) {
                string path=PathFor(row.Key);
                if(!pins.HasFile(path)) continue;
                using(var input=pins.Read(path)) {
                    if(Bundle.Matches(input,row.Value))
                        throw new IOException("识别到 GitHub 公开 v0.3.4 的发行文件，此通用包仅支持已验证的本地分发版。");
                }
                if(row.Key.Contains("/"))
                    throw new IOException("发现已改动的公开版本发行文件："+row.Key);
            }
        }
        string manifest=Path.Combine(Root,"base-files.json");
        if(Fs.Attributes(manifest).HasValue)
            using(var input=pins.Read(manifest))
                if(Bundle.Hash(input)!=Version.Manifest)throw new IOException("旧版安装清单与已验证的发布不匹配。");
        int n=0;
        foreach(var row in Version.Rows) {
            stop.ThrowIfCancellationRequested();
            string source=PathFor(row.Key);
            using (var input=pins.Read(source)) {
                if(!Bundle.Matches(input,row.Value))throw new IOException("旧版文件缺失或已改动："+row.Key);
            }
            if(rememberFiles && !ByHash.ContainsKey(row.Value.Hash))ByHash.Add(row.Value.Hash,source);
            if(progress!=null)progress(3+(++n*44)/Version.Rows.Count,"正在验证本地 v"+Version.Tag+" 的原始文件");
        }
    }
}
