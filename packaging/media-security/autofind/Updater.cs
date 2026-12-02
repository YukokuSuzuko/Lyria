using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Threading;
using Microsoft.Win32.SafeHandles;

internal sealed class Stage : IDisposable {
    const string MainProgram="v0.6.4/Lyria.exe";
    readonly string root, destination, pendingFile;
    readonly List<string> files=new List<string>();
    readonly List<string> folders=new List<string>();
    readonly HashSet<string> folderSet=new HashSet<string>(StringComparer.OrdinalIgnoreCase);
    readonly Pins pins;
    SafeFileHandle stage;
    bool published;
    public Stage(string target) {
        destination=target;
        root=Path.Combine(Path.GetDirectoryName(target),".lyria-stage-"+Guid.NewGuid().ToString("N").Substring(0,16));
        pendingFile=Guid.NewGuid().ToString("N").Substring(0,12)+".partial";
        Fs.NewDirectory(root);
        try {stage=Fs.OpenDirectory(root,true);}
        catch {Directory.Delete(root,false);throw;}
        pins=new Pins(root);folderSet.Add(root);
    }
    string Output(string relative) {
        string path=Path.Combine(root,relative.Replace('/','\\'));
        return relative.EndsWith(".exe",StringComparison.OrdinalIgnoreCase)?path+"."+pendingFile:path;
    }
    void EnsureDir(string dir) {
        if(folderSet.Contains(dir))return;
        EnsureDir(Path.GetDirectoryName(dir));Fs.NewDirectory(dir);
        folders.Add(dir);folderSet.Add(dir);pins.Hold(dir);
    }
    void CheckTree(string directory,HashSet<string> expected,HashSet<string> visited) {
        foreach(string p in Directory.EnumerateFileSystemEntries(directory)) {
            uint? attrs=Fs.Attributes(p);
            if(!attrs.HasValue||(attrs.Value&0x400)!=0)throw new IOException("输出暂存目录中出现链接或异常文件。");
            if((attrs.Value&16)!=0) {
                if(!folderSet.Contains(p))throw new IOException("暂存目录含有非发行目录。");
                pins.Hold(p);CheckTree(p,expected,visited);
            } else if(!expected.Contains(p)||!visited.Add(p))throw new IOException("暂存目录含有非发行文件。");
        }
    }
    public void Build(Bundle bundle,Installation source,Pins input,Action<int,string> progress,CancellationToken stop) {
        int count=bundle.Target.Count,i=0;
        byte[] buffer=new byte[128*1024];
        foreach(var row in bundle.Target) {
            stop.ThrowIfCancellationRequested();
            string output=Output(row.Key);EnsureDir(Path.GetDirectoryName(output));
            string from;
            using(var src=source.ByHash.TryGetValue(row.Value.Hash,out from)?(Stream)input.Read(from):bundle.Open(row.Value.Hash))
            using(var dst=new FileStream(output,FileMode.CreateNew,FileAccess.Write,FileShare.None,8192)) {
                files.Add(output);long size=0;int n;
                while((n=src.Read(buffer,0,buffer.Length))>0) {
                    stop.ThrowIfCancellationRequested();
                    size+=n;if(size>row.Value.Size)throw new IOException("来源文件大小发生变化："+row.Key);
                    dst.Write(buffer,0,n);
                }
                if(size!=row.Value.Size)throw new IOException("来源文件不完整："+row.Key);
            }
            progress(47+(++i*30)/count,"正在生成独立 v0.6.4 目录");
        }
        i=0;
        foreach(var row in bundle.Target) {
            stop.ThrowIfCancellationRequested();
            using(var file=pins.Read(Output(row.Key))) {
                if(!Bundle.Matches(file,row.Value))throw new IOException("目标文件 SHA-256 校验失败："+row.Key);
            }
            progress(77+(++i*21)/count,"正在逐文件复核目标内容");
        }
        var expected=new HashSet<string>(files,StringComparer.OrdinalIgnoreCase);
        var visited=new HashSet<string>(StringComparer.OrdinalIgnoreCase);
        CheckTree(root,expected,visited);
        if(visited.Count!=count)throw new IOException("目标文件数量与 v0.6.4 清单不符。");
        stop.ThrowIfCancellationRequested();
        if(Fs.Attributes(destination).HasValue)throw new IOException("目标目录已存在，请另选新目录。");
        var programs=bundle.Target.Keys.Where(k=>k.EndsWith(".exe",StringComparison.OrdinalIgnoreCase))
            .OrderBy(k=>k==MainProgram?1:0);
        foreach(string key in programs) {
            string masked=Output(key),real=Path.Combine(root,key.Replace('/','\\'));
            File.Move(masked,real);files[files.IndexOf(masked)]=real;
        }
        pins.Dispose();
        Fs.RenameDirectory(stage,root,destination);published=true;
    }
    public void Dispose() {
        if(!published) {
            // Remove only entries this run created. Never traverse an unknown or linked directory.
            foreach(string p in Enumerable.Reverse(files)) {
                try {pins.Hold(Path.GetDirectoryName(p));File.Delete(p);} catch(IOException){} catch(UnauthorizedAccessException){}
            }
            foreach(string p in Enumerable.Reverse(folders)) {
                try {pins.Release(p);Directory.Delete(p,false);} catch(IOException){} catch(UnauthorizedAccessException){}
            }
        }
        pins.Dispose();if(stage!=null)stage.Dispose();
        if(!published) {try {Directory.Delete(root,false);}catch(IOException){}catch(UnauthorizedAccessException){}}
    }
}

internal static class Updater {
    public static string Run(string inputDirectory,string outputDirectory,Action<int,string> progress,CancellationToken stop) {
        progress(0,"正在校验通用包");
        using(var bundle=new Bundle(stop))
        using(var input=new Pins())
        using(var output=new Pins()) {
            var source=Installation.Find(inputDirectory,bundle,input);
            string dest=Fs.Local(outputDirectory);
            if(Fs.Within(dest,source.Root)||Fs.Within(source.Root,dest))
                throw new IOException("新目录必须位于旧安装目录以外。");
            string parent=Path.GetDirectoryName(dest);
            if(String.IsNullOrWhiteSpace(parent))throw new IOException("请选择已有父目录下的新文件夹。");
            var parentPin=output.Hold(parent);
            if(Fs.Within(Fs.ActualDirectory(parentPin),Fs.ActualDirectory(input.Hold(source.Root))))
                throw new IOException("新目录必须位于旧安装目录以外。");
            if(Fs.Attributes(dest).HasValue) throw new IOException("目标已存在。请选择尚未创建的独立目录。");
            long bytes=bundle.Target.Values.Sum(r=>r.Size);
            if(new DriveInfo(Path.GetPathRoot(dest)).AvailableFreeSpace<bytes)
                throw new IOException("目标磁盘空间不足，生成新版约需 2 GB 可用空间。");
            source.Verify(bundle,input,progress,stop);
            stop.ThrowIfCancellationRequested();
            using(var staging=new Stage(dest))staging.Build(bundle,source,input,progress,stop);
            return "已识别本地 v"+source.Version.Tag+"。已验证 "+bundle.Target.Count.ToString("N0")+" 个输出文件。\r\n打开新版："+Path.Combine(dest,@"v0.6.4\Lyria.exe");
        }
    }
}
