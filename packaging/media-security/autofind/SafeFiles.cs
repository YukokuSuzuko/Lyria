using System;
using System.Collections.Generic;
using System.ComponentModel;
using System.IO;
using System.Runtime.InteropServices;
using System.Text;
using System.Text.RegularExpressions;
using Microsoft.Win32.SafeHandles;

internal static class Fs {
    const uint ReadAttributes=0x80, GenericRead=0x80000000, DeleteAccess=0x10000;
    const uint DirectoryFlag=0x02000000, NoFollow=0x00200000, Seq=0x08000000;
    [StructLayout(LayoutKind.Sequential)] struct Info {
        public uint Attributes;
        public System.Runtime.InteropServices.ComTypes.FILETIME Created, Accessed, Written;
        public uint Serial, SizeHigh, SizeLow, Links, IndexHigh, IndexLow;
    }
    [DllImport("kernel32.dll", CharSet=CharSet.Unicode, SetLastError=true)]
    static extern SafeFileHandle CreateFileW(string name,uint access,uint share,IntPtr security,uint creation,uint flags,IntPtr template);
    [DllImport("kernel32.dll", SetLastError=true)]
    static extern bool GetFileInformationByHandle(SafeFileHandle handle,out Info value);
    [DllImport("kernel32.dll", CharSet=CharSet.Unicode, SetLastError=true)]
    static extern bool CreateDirectoryW(string name,IntPtr security);
    [DllImport("kernel32.dll", CharSet=CharSet.Unicode, SetLastError=true)]
    static extern uint GetFileAttributesW(string name);
    [DllImport("kernel32.dll", SetLastError=true)]
    static extern bool SetFileInformationByHandle(SafeFileHandle handle,int kind,IntPtr info,uint count);
    [DllImport("kernel32.dll", CharSet=CharSet.Unicode, SetLastError=true)]
    static extern uint GetFinalPathNameByHandleW(SafeFileHandle handle,StringBuilder path,uint capacity,uint flags);
    public static string ActualDirectory(SafeFileHandle handle) {
        var output=new StringBuilder(512);
        uint count=GetFinalPathNameByHandleW(handle,output,(uint)output.Capacity,0);
        if(count>=output.Capacity) {
            output=new StringBuilder(checked((int)count+1));
            count=GetFinalPathNameByHandleW(handle,output,(uint)output.Capacity,0);
        }
        if(count==0||count>=output.Capacity)throw Error("无法核对目录实际路径",Marshal.GetLastWin32Error());
        return output.ToString();
    }
    static bool SameDirectoryAt(SafeFileHandle existing,string path) {
        using(var pathHandle=CreateFileW(Native(path),ReadAttributes,7,IntPtr.Zero,3,DirectoryFlag|NoFollow,IntPtr.Zero)) {
            if(pathHandle.IsInvalid)return false;
            Info a,b;
            if(!GetFileInformationByHandle(existing,out a)||!GetFileInformationByHandle(pathHandle,out b))return false;
            if((b.Attributes&0x410)!=0x10)return false;
            if(a.IndexHigh==0 && a.IndexLow==0)
                return String.Equals(ActualDirectory(existing),ActualDirectory(pathHandle),StringComparison.OrdinalIgnoreCase);
            return a.Serial==b.Serial && a.IndexHigh==b.IndexHigh && a.IndexLow==b.IndexLow;
        }
    }
    static Exception Error(string name,int code) {
        return new IOException(name+"  ·  "+new Win32Exception(code).Message);
    }
    static readonly Regex Device=new Regex(@"^(CON|PRN|NUL|AUX|CLOCK\$|CONIN\$|CONOUT\$|COM[0-9¹²³]|LPT[0-9¹²³])(\.|$)",RegexOptions.IgnoreCase|RegexOptions.CultureInvariant);
    public static void Component(string part) {
        if (String.IsNullOrEmpty(part) || part=="." || part==".." || part.TrimEnd(' ','.')!=part
                || part.IndexOfAny(Path.GetInvalidFileNameChars())>=0 || Device.IsMatch(part))
            throw new InvalidDataException("目录或文件名无效。");
    }
    public static string Relative(string path) {
        if (String.IsNullOrEmpty(path)||path.Contains("\\")||path.StartsWith("/")) throw new InvalidDataException("清单路径无效。");
        foreach (string p in path.Split('/')) Component(p);
        return path;
    }
    public static string Local(string raw) {
        if (String.IsNullOrWhiteSpace(raw)) throw new IOException("请选择本机目录。");
        string input=raw.Trim().Replace('/','\\');
        if (!Regex.IsMatch(input,@"^[A-Za-z]:\\")||input.Substring(2).Contains(":"))
            throw new IOException("请选择本地磁盘上的完整目录路径。");
        string tail=input.Substring(3).TrimEnd('\\');
        if (tail.Length>0) foreach (string part in tail.Split('\\')) Component(part);
        string path=Path.GetFullPath(input);
        DriveType type=new DriveInfo(Path.GetPathRoot(path)).DriveType;
        if (type!=DriveType.Fixed && type!=DriveType.Removable && type!=DriveType.Ram)
            throw new IOException("请选择本机磁盘或可移动磁盘。");
        return path.Length==3?path:path.TrimEnd('\\');
    }
    public static bool Within(string child,string parent) {
        return child.Equals(parent,StringComparison.OrdinalIgnoreCase) ||
               child.StartsWith(parent.TrimEnd('\\')+"\\",StringComparison.OrdinalIgnoreCase);
    }
    static string Native(string path) {return @"\\?\"+path;}
    public static uint? Attributes(string path) {
        uint attr=GetFileAttributesW(Native(path));
        if (attr!=UInt32.MaxValue) return attr;
        int code=Marshal.GetLastWin32Error();
        if (code==2||code==3) return null;
        throw Error(path,code);
    }
    public static void NewDirectory(string path) {
        if (!CreateDirectoryW(Native(path),IntPtr.Zero)) throw Error(path,Marshal.GetLastWin32Error());
    }
    static SafeFileHandle Open(string path,bool directory,bool move) {
        uint flags=NoFollow|(directory?DirectoryFlag:Seq);
        SafeFileHandle h=CreateFileW(Native(path),directory?(ReadAttributes|(move?DeleteAccess:0)):GenericRead,1,IntPtr.Zero,3,flags,IntPtr.Zero);
        if (h.IsInvalid) {int code=Marshal.GetLastWin32Error();h.Dispose();throw Error(path,code);}
        Info info;
        if (!GetFileInformationByHandle(h,out info)) {
            int code=Marshal.GetLastWin32Error();h.Dispose();throw Error(path,code);
        }
        if ((info.Attributes&0x400)!=0 || ((info.Attributes&0x10)!=0)!=directory) {
            h.Dispose();throw new IOException("发现链接、重解析点或类型异常的路径："+path);
        }
        return h;
    }
    public static SafeFileHandle OpenDirectory(string p,bool move) {return Open(p,true,move);}
    public static FileStream Read(string path) {
        SafeFileHandle h=Open(path,false,false);
        try {return new FileStream(h,FileAccess.Read,1024*128,false);}
        catch {h.Dispose();throw;}
    }
    static void MoveHandle(SafeFileHandle stage,string destination) {
        string full=Local(destination);
        byte[] name=Encoding.Unicode.GetBytes(full);
        int pointerOffset=IntPtr.Size==8?8:4;
        int lengthOffset=pointerOffset+IntPtr.Size;
        int nameOffset=lengthOffset+4;
        // Windows also reads the DOS name as a terminated UTF-16 string.
        // FileNameLength excludes the terminator; the allocated buffer must include it.
        int size=checked(nameOffset+name.Length+sizeof(char));
        IntPtr mem=Marshal.AllocHGlobal(size);
        try {
            Marshal.Copy(new byte[size],0,mem,size);
            Marshal.WriteIntPtr(mem,pointerOffset,IntPtr.Zero);
            Marshal.WriteInt32(mem,lengthOffset,name.Length);
            Marshal.Copy(name,0,IntPtr.Add(mem,nameOffset),name.Length);
            Marshal.WriteInt16(mem,nameOffset+name.Length,0);
            if (!SetFileInformationByHandle(stage,3,mem,(uint)size)) throw Error(full,Marshal.GetLastWin32Error());
        } finally {Marshal.FreeHGlobal(mem);}
    }
    public static void RenameDirectory(SafeFileHandle stage,string previous,string destination) {
        MoveHandle(stage,destination);
        if(SameDirectoryAt(stage,destination))return;
        MoveHandle(stage,previous);
        throw new IOException("系统未把目录交付到所选路径，已撤回本次生成结果。");
    }
}

internal sealed class Pins : IDisposable {
    readonly Dictionary<string,SafeFileHandle> owned=new Dictionary<string,SafeFileHandle>(StringComparer.OrdinalIgnoreCase);
    readonly string boundary;
    public Pins(string trustedBoundary=null) {boundary=trustedBoundary;}
    public SafeFileHandle Hold(string path) {
        if (String.Equals(path,boundary,StringComparison.OrdinalIgnoreCase)) return null;
        SafeFileHandle existing;
        if (owned.TryGetValue(path,out existing)) return existing;
        string parent=Path.GetDirectoryName(path);
        if (!String.IsNullOrEmpty(parent)) Hold(parent);
        var h=Fs.OpenDirectory(path,false);owned.Add(path,h);return h;
    }
    public void Release(string path) {
        SafeFileHandle handle;
        if (owned.TryGetValue(path,out handle)) {owned.Remove(path);handle.Dispose();}
    }
    // Check each ancestor before testing an optional marker. A missing directory is ordinary
    // for an optional release file, but a junction must never lead the read elsewhere.
    bool HasDirectory(string path) {
        if (String.Equals(path,boundary,StringComparison.OrdinalIgnoreCase)||owned.ContainsKey(path)) return true;
        string parent=Path.GetDirectoryName(path);
        if(parent!=null && !HasDirectory(parent)) return false;
        if(!Fs.Attributes(path).HasValue) return false;
        Hold(path);return true;
    }
    public bool HasFile(string path) {
        return HasDirectory(Path.GetDirectoryName(path)) && Fs.Attributes(path).HasValue;
    }
    public FileStream Read(string path) {Hold(Path.GetDirectoryName(path));return Fs.Read(path);}
    public void Dispose() {foreach (var h in owned.Values) h.Dispose();owned.Clear();}
}
