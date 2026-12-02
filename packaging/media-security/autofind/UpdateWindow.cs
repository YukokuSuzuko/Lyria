using System;
using System.Drawing;
using System.IO;
using System.Reflection;
using System.Threading;
using System.Threading.Tasks;
using System.Windows.Forms;

[assembly: AssemblyTitle("Lyria STUDIO 离线增量更新")]
[assembly: AssemblyProduct("Lyria STUDIO")]
[assembly: AssemblyFileVersion("0.6.4.0")]
[assembly: AssemblyVersion("0.6.4.0")]
[assembly: AssemblyInformationalVersion("0.6.4 universal delta with installation discovery")]

internal sealed class UpdateWindow : Form {
    readonly TextBox source=new TextBox{Name="sourcePath",AccessibleName="旧版所在目录",Dock=DockStyle.Fill};
    readonly TextBox destination=new TextBox{Name="outputPath",AccessibleName="新版独立目录",Dock=DockStyle.Fill};
    readonly TextBox status=new TextBox{Name="updateStatus",AccessibleName="更新结果",Multiline=true,
        ReadOnly=true,ScrollBars=ScrollBars.Vertical,Dock=DockStyle.Fill,TabStop=false};
    readonly ProgressBar progress=new ProgressBar{Name="updateProgress",Dock=DockStyle.Fill};
    readonly Button chooseSource=new Button{Name="chooseSource",Text="浏览旧版…",AutoSize=true};
    readonly Button chooseOutput=new Button{Name="chooseOutput",Text="选父目录…",AutoSize=true};
    readonly Button build=new Button{Name="buildUpdate",Text="生成 v0.6.4",AutoSize=true,Enabled=false};
    readonly Button cancel=new Button{Name="cancelUpdate",Text="取消操作",Enabled=false,AutoSize=true};
    readonly Label discoveryStatus=new Label{Name="discoveryStatus",AccessibleName="查找状态",AutoSize=true,
        Anchor=AnchorStyles.Left,Text="正在查找旧版安装位置…"};
    readonly ComboBox choices=new ComboBox{Name="foundInstallations",AccessibleName="选择已核验的旧版",
        Dock=DockStyle.Fill,DropDownStyle=ComboBoxStyle.DropDownList,Visible=false};
    readonly Button stopSearch=new Button{Name="stopDiscovery",Text="停止查找",AutoSize=true};
    readonly InstallFinder finder;
    CancellationTokenSource running,search;
    bool closeAfter,sourceTouched,settingSource;
    string suggestion="";
    static Label Caption(string text) {return new Label{Text=text,AutoSize=true,Anchor=AnchorStyles.Left};}
    public UpdateWindow(InstallFinder installFinder) {
        finder=installFinder;
        Text="Lyria STUDIO · 离线增量更新";Name="lyriaUniversalDelta";StartPosition=FormStartPosition.CenterScreen;
        AutoScaleMode=AutoScaleMode.Dpi;Font=new Font("Microsoft YaHei UI",10);
        ClientSize=new Size(794,490);MinimumSize=new Size(620,465);
        var grid=new TableLayoutPanel{Dock=DockStyle.Fill,Padding=new Padding(23,15,23,16),ColumnCount=2,RowCount=11};
        grid.ColumnStyles.Add(new ColumnStyle(SizeType.Percent,100));grid.ColumnStyles.Add(new ColumnStyle(SizeType.AutoSize));
        for(int row=0;row<11;row++)grid.RowStyles.Add(new RowStyle(row==9?SizeType.Percent:SizeType.AutoSize,row==9?100:0));
        var title=Caption("生成独立的 Lyria v0.6.4");title.Font=new Font(Font.FontFamily,17,FontStyle.Bold);
        grid.Controls.Add(title,0,0);grid.SetColumnSpan(title,2);
        var intro=Caption("支持本地分发的 v0.33、v0.3.4、v0.6.1。");
        intro.Margin=new Padding(3,4,3,8);grid.Controls.Add(intro,0,1);grid.SetColumnSpan(intro,2);
        grid.Controls.Add(discoveryStatus,0,2);grid.Controls.Add(stopSearch,1,2);
        grid.Controls.Add(choices,0,3);grid.SetColumnSpan(choices,2);
        grid.Controls.Add(Caption("旧版安装或解压目录"),0,4);grid.Controls.Add(source,0,5);grid.Controls.Add(chooseSource,1,5);
        grid.Controls.Add(Caption("要创建的新版目录"),0,6);grid.Controls.Add(destination,0,7);grid.Controls.Add(chooseOutput,1,7);
        progress.Margin=new Padding(3,10,3,5);grid.Controls.Add(progress,0,8);grid.SetColumnSpan(progress,2);
        status.Text="确认旧版和新位置后，点击「生成 v0.6.4」。工程与个人设置保存在原处。";
        grid.Controls.Add(status,0,9);grid.SetColumnSpan(status,2);
        var buttons=new FlowLayoutPanel{Dock=DockStyle.Fill,AutoSize=true,FlowDirection=FlowDirection.RightToLeft,WrapContents=false};
        buttons.Controls.Add(build);buttons.Controls.Add(cancel);grid.Controls.Add(buttons,0,10);grid.SetColumnSpan(buttons,2);
        Controls.Add(grid);
        chooseSource.Click+=(s,e)=>Browse(true);chooseOutput.Click+=(s,e)=>Browse(false);
        source.TextChanged+=(s,e)=>{if(!settingSource)sourceTouched=true;EnableBuild();};
        destination.TextChanged+=(s,e)=>EnableBuild();
        source.Leave+=(s,e)=>SuggestDestination();
        choices.SelectionChangeCommitted+=(s,e)=>{
            var choice=choices.SelectedItem as FoundInstall;
            if(choice!=null){sourceTouched=true;UseSource(choice.ProgramDirectory);}
        };
        stopSearch.Click+=(s,e)=>StopSearching();
        build.Click+=StartUpdate;
        cancel.Click+=(s,e)=>{if(running!=null){running.Cancel();cancel.Enabled=false;status.Text="正在取消并清理暂存文件…";}};
        Shown+=(s,e)=>Discover();
        FormClosing+=(s,e)=>{
            StopSearching();
            if(running!=null){e.Cancel=true;closeAfter=true;running.Cancel();cancel.Enabled=false;status.Text="正在取消并清理暂存文件…";}
        };
    }
    void EnableBuild() {
        build.Enabled=running==null && !String.IsNullOrWhiteSpace(source.Text) && !String.IsNullOrWhiteSpace(destination.Text);
    }
    void UseSource(string directory) {
        settingSource=true;
        try{source.Text=directory;}finally{settingSource=false;}
        SuggestDestination();
    }
    void StopSearching() {
        if(search==null)return;
        var current=search;search=null;current.Cancel();
        stopSearch.Visible=false;
        discoveryStatus.Text="已停止查找，可手动选择旧版目录。";
    }
    async void Discover() {
        var active=new CancellationTokenSource();search=active;
        IProgress<string> message=new Progress<string>(s=>{
            if(search==active&&!IsDisposed)discoveryStatus.Text=s;
        });
        try {
            var matches=await Task.Run(()=>finder.Search(active.Token,message.Report),active.Token);
            if(search!=active||IsDisposed)return;
            if(matches.Count==0) {
                discoveryStatus.Text="未找到可升级的旧版。其他位置的便携版可手动浏览。";
            } else if(matches.Count==1) {
                if(!sourceTouched)UseSource(matches[0].ProgramDirectory);
                discoveryStatus.Text=sourceTouched?"找到 1 个可升级的旧版，已保留手动输入。":
                    "已找到 1 个可升级的旧版：v"+matches[0].Version+"。";
            } else {
                choices.BeginUpdate();
                try{foreach(var match in matches)choices.Items.Add(match);choices.SelectedIndex=-1;}
                finally{choices.EndUpdate();}
                choices.Visible=true;
                discoveryStatus.Text="找到 "+matches.Count+" 个可升级的旧版。请从列表选择，或手动浏览。";
            }
        } catch(OperationCanceledException){} catch(Exception failure){
            if(search==active&&!IsDisposed)discoveryStatus.Text="查找未完成："+failure.Message;
        } finally {
            if(search==active){search=null;if(!IsDisposed)stopSearch.Visible=false;}
            active.Dispose();
        }
    }
    void Browse(bool old) {
        using(var picker=new FolderBrowserDialog()){
            picker.Description=old?"选择原先安装或解压的 Lyria 目录":"选择新版本要放置的父目录";
            picker.ShowNewFolderButton=false;
            if(picker.ShowDialog(this)!=DialogResult.OK)return;
            if(old){sourceTouched=true;UseSource(picker.SelectedPath);}
            else destination.Text=Path.Combine(picker.SelectedPath,"Lyria-v0.6.4");
        }
    }
    void SuggestDestination() {
        if(destination.Text.Length!=0&&destination.Text!=suggestion)return;
        try{
            string root=Fs.Local(source.Text);
            using(var pins=new Pins()){
                pins.Hold(root);
                if(Fs.Attributes(Path.Combine(root,"Lyria.exe")).HasValue&&!Fs.Attributes(Path.Combine(root,"shared-runtime")).HasValue)
                    root=Path.GetDirectoryName(root);
            }
            string parent=Path.GetDirectoryName(root);
            if(parent!=null){suggestion=Path.Combine(parent,"Lyria-v0.6.4");destination.Text=suggestion;}
        } catch(IOException){}catch(InvalidDataException){}catch(UnauthorizedAccessException){}catch(ArgumentException){}
    }
    async void StartUpdate(object sender,EventArgs e) {
        if(running!=null)return;
        StopSearching();
        string input=source.Text,output=destination.Text;running=new CancellationTokenSource();
        var token=running.Token;
        choices.Enabled=build.Enabled=chooseSource.Enabled=chooseOutput.Enabled=source.Enabled=destination.Enabled=false;
        cancel.Enabled=true;progress.Value=0;status.Text="正在检查…";
        int last=-1;
        Action<int,string> report=(value,text)=>{
            if(value==last)return;last=value;
            BeginInvoke((Action)(()=>{progress.Value=value;if(!token.IsCancellationRequested)status.Text=text+"  "+value+"%";}));
        };
        try{
            string result=await Task.Run(()=>Updater.Run(input,output,report,token),token);
            progress.Value=100;status.Text="完成\r\n"+result;
        } catch(OperationCanceledException){status.Text="已取消。目标目录未创建。";}
          catch(Exception failure){progress.Value=0;status.Text="未完成\r\n"+failure.Message+"\r\n请检查所选位置，或使用 Lyria v0.6.4 完整 Windows 安装包。";}
        finally {
            running.Dispose();running=null;cancel.Enabled=false;
            choices.Enabled=chooseSource.Enabled=chooseOutput.Enabled=source.Enabled=destination.Enabled=true;EnableBuild();
            if(closeAfter)Close();
        }
    }
    [STAThread] static void Main() {
        AppContext.SetSwitch("Switch.System.IO.UseLegacyPathHandling",false);
        AppContext.SetSwitch("Switch.System.IO.BlockLongPaths",false);
        Application.EnableVisualStyles();Application.SetCompatibleTextRenderingDefault(false);
        Application.Run(new UpdateWindow(InstallFinder.ForWindows()));
    }
}
