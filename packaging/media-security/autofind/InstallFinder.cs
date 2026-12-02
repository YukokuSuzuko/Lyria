using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Reflection;
using System.Security;
using System.Text.RegularExpressions;
using System.Threading;
using Microsoft.Win32;

internal sealed class FoundInstall {
    public readonly string Version, ProgramDirectory;
    public FoundInstall(Installation install) {Version=install.Version.Tag;ProgramDirectory=install.AppDir;}
    public override string ToString() {return "v"+Version+"   ·   "+ProgramDirectory;}
}

internal sealed class InstallFinder {
    const string Uninstall=@"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall";
    static readonly Regex Product=new Regex(
        @"^Lyria(?:[\s_-]+STUDIO)?(?:[\s_-]+v?(?:0\.33|0\.3\.4|0\.6\.1))?(?:[\s_-]+(?:Beta|测试版))?(?:\s*\((?:Windows\s+)?(?:x64|64[- ]bit)\))?$",
        RegexOptions.IgnoreCase|RegexOptions.CultureInvariant);
    readonly string nearby,localData,knownLocalData;
    readonly Func<RegistryHive,RegistryView,RegistryKey> openUninstall;
    internal InstallFinder(string nearbyDirectory,string localAppData,Func<RegistryHive,RegistryView,RegistryKey> openRoot,string knownLocalAppData=null) {
        nearby=nearbyDirectory;localData=localAppData;knownLocalData=knownLocalAppData;openUninstall=openRoot;
    }
    internal static InstallFinder ForWindows() {
        string local=Environment.GetEnvironmentVariable("LOCALAPPDATA");
        string known=Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData,Environment.SpecialFolderOption.DoNotVerify);
        if(String.IsNullOrWhiteSpace(local))local=known;
        return new InstallFinder(Path.GetDirectoryName(Assembly.GetExecutingAssembly().Location),local,OpenWindowsRoot,known);
    }
    static RegistryKey OpenWindowsRoot(RegistryHive hive,RegistryView view) {
        using(var root=RegistryKey.OpenBaseKey(hive,view))return root.OpenSubKey(Uninstall,false);
    }
    static bool Unavailable(Exception e) {
        return e is IOException || e is UnauthorizedAccessException || e is SecurityException ||
               e is InvalidDataException || e is ArgumentException || e is NotSupportedException;
    }
    static string Value(RegistryKey key,string name) {
        return key.GetValue(name,null,RegistryValueOptions.DoNotExpandEnvironmentNames) as string;
    }
    string DirValue(string value,bool allowVolumeRoot=false) {
        if(String.IsNullOrWhiteSpace(value)||value.Length>32760)return null;
        string path=value.Trim();
        if(path.Length>1 && path[0]=='"' && path[path.Length-1]=='"')path=path.Substring(1,path.Length-2);
        // Only expand a known folder token at the start. Registry strings are never commands.
        if(path.StartsWith("%",StringComparison.Ordinal)) {
            int end=path.IndexOf('%',1);
            if(end<1||end+1>=path.Length||path[end+1]!='\\')return null;
            string env=path.Substring(1,end-1),prefix;
            if(env.Equals("LOCALAPPDATA",StringComparison.OrdinalIgnoreCase))prefix=localData;
            else if(new[]{"ProgramFiles","ProgramFiles(x86)","ProgramW6432"}.Contains(env,StringComparer.OrdinalIgnoreCase))
                prefix=Environment.GetEnvironmentVariable(env);
            else return null;
            if(String.IsNullOrEmpty(prefix))return null;
            path=prefix.TrimEnd('\\')+path.Substring(end+1);
        }
        try {
            path=Fs.Local(path);
            return allowVolumeRoot || Path.GetDirectoryName(path)!=null ? path : null;
        } catch(Exception ex){if(!Unavailable(ex))throw;return null;}
    }
    string IconDirectory(string value) {
        if(String.IsNullOrWhiteSpace(value))return null;
        string path=value.Trim();
        int comma=path.LastIndexOf(',');
        int icon;
        if(comma>0 && Int32.TryParse(path.Substring(comma+1).Trim(),out icon))path=path.Substring(0,comma).Trim();
        path=DirValue(path);
        return path!=null && String.Equals(Path.GetFileName(path),"Lyria.exe",StringComparison.OrdinalIgnoreCase)
            ?Path.GetDirectoryName(path):null;
    }
    void AddRegistrations(List<string> dirs,CancellationToken stop) {
        foreach(var hive in new[]{RegistryHive.CurrentUser,RegistryHive.LocalMachine})
        foreach(var view in new[]{RegistryView.Registry64,RegistryView.Registry32}) {
            stop.ThrowIfCancellationRequested();
            try {
                using(var root=openUninstall(hive,view)) {
                    if(root==null)continue;
                    foreach(string name in root.GetSubKeyNames()) {
                        stop.ThrowIfCancellationRequested();
                        try {
                            using(var key=root.OpenSubKey(name,false)) {
                                if(key==null)continue;
                                string label=Value(key,"DisplayName");
                                if(!Product.IsMatch((String.IsNullOrWhiteSpace(label)?name:label).Trim()))continue;
                                string dir=DirValue(Value(key,"InstallLocation"));
                                if(dir!=null)dirs.Add(dir);
                                string icon=IconDirectory(Value(key,"DisplayIcon"));
                                if(icon!=null)dirs.Add(icon);
                            }
                        } catch(Exception ex){if(!Unavailable(ex))throw;}
                    }
                }
            } catch(Exception ex){if(!Unavailable(ex))throw;}
        }
    }
    List<string> Hints(Bundle bundle,CancellationToken stop) {
        var dirs=new List<string>();
        AddRegistrations(dirs,stop);
        string beside=DirValue(nearby,true);
        var localRoots=new[]{DirValue(knownLocalData),DirValue(localData)}.Where(x=>x!=null).Distinct(StringComparer.OrdinalIgnoreCase).ToList();
        foreach(var v in bundle.Versions) {
            string baseName="Lyria-v"+v.Tag;
            foreach(string local in localRoots)dirs.Add(Path.Combine(local,"Programs",baseName+"-Beta"));
            if(beside!=null) {
                foreach(string name in new[]{baseName,baseName+"-Beta",baseName+"-Portable-Windows-x64","Lyria-"+v.Tag+"-Windows-x64"}) {
                    string neighbor=Path.Combine(beside,name);dirs.Add(neighbor);dirs.Add(Path.Combine(neighbor,"package"));
                }
            }
        }
        if(beside!=null){
            if(Path.GetDirectoryName(beside)!=null)dirs.Add(beside);
            dirs.Add(Path.Combine(beside,"package"));
        }
        return dirs.Distinct(StringComparer.OrdinalIgnoreCase).ToList();
    }
    public List<FoundInstall> Search(CancellationToken stop,Action<string> notify) {
        var found=new List<FoundInstall>();
        var attempted=new HashSet<string>(StringComparer.OrdinalIgnoreCase);
        var exactPaths=new HashSet<string>(StringComparer.OrdinalIgnoreCase);
        using(var bundle=new Bundle(stop)) {
            foreach(string hint in Hints(bundle,stop)) {
                // Candidate directories are strictly named. Never enumerate a user's folders.
                foreach(string folder in new[]{hint}.Concat(bundle.Versions.Select(v=>Path.Combine(hint,"v"+v.Tag)))) {
                    stop.ThrowIfCancellationRequested();
                    if(!exactPaths.Add(folder))continue;
                    try {
                        using(var pins=new Pins()) {
                            if(!pins.HasFile(Path.Combine(folder,"Lyria.exe")))continue;
                            string physical=Fs.ActualDirectory(pins.Hold(folder));
                            if(!attempted.Add(physical))continue;
                            var candidate=Installation.AtProgramDirectory(folder,bundle,pins);
                            if(candidate==null || !candidate.HasReleaseLayout(pins))continue;
                            notify("正在后台核对本地 v"+candidate.Version.Tag+" 的安装文件，可继续手动选择。");
                            candidate.Verify(bundle,pins,null,stop,rememberFiles:false);
                            found.Add(new FoundInstall(candidate));
                        }
                    } catch(Exception ex){if(!Unavailable(ex))throw;}
                }
            }
        }
        return found.OrderBy(v=>v.ProgramDirectory,StringComparer.OrdinalIgnoreCase).ToList();
    }
}
