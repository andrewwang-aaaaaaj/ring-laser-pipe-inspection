using System;
using System.IO;
using System.Linq;
using System.Threading;
using System.Threading.Tasks;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Media;
using System.Windows.Media.Imaging;
using Microsoft.Win32;
using static Scaner.Theme;

namespace Scaner {
internal partial class Main {
    void Acquire()=>AcquireFrom(null);
    void AcquireFrom(string folder){
        Pause();
        if(!CanReplace())return;
        var setup=new Acquisition(this);
        if(folder!=null)setup.UseFolder(folder);
        if(setup.ShowDialog()==true&&setup.Result!=null)ReplaceWindow(new Main(setup.Result){unsaved=true});
    }
    bool unsaved;
    bool CanReplace(){
        if(!unsaved)return true;
        var answer=MessageBox.Show(this,"当前检测任务尚未保存。现在保存吗？","保留检测结果",MessageBoxButton.YesNoCancel,MessageBoxImage.Question);
        if(answer==MessageBoxResult.Yes){SaveTask();return !unsaved;}
        return answer==MessageBoxResult.No;
    }
    void SaveTask()=>Save($"管道检测_{DateTime.Now:yyyyMMdd_HHmmss}","rscan",path=>{Data.SaveJob(path);unsaved=false;});
    Grid History(){
        var g=GridOf("50 * 50");
        bench=Table("FileName|图像来源","Time|时间 s|F3","Position|位置 mm|F2","Coverage|覆盖率","Peak|峰值 mm|F3",
            "Candidates|候选数","Sensor|IMU","Ax|ax|F3","Ay|ay|F3","Az|az|F3");
        bench.Columns[0].MinWidth=175;
        trialFilter=Choice(new[]{"全部帧","有候选","无 IMU","覆盖率 < 95%"});
        var count=T("",12,Muted);
        void Filter(){
            var a=Data.frames.Where(f=>trialFilter.SelectedIndex==0||(trialFilter.SelectedIndex==1?f.Candidates>0:
                trialFilter.SelectedIndex==2?!f.hasImu:f.coverage<.95)).ToList();
            bench.ItemsSource=a;count.Text=$"   {a.Count} / {Data.frames.Length} 帧    ·    IMU 同步 {Data.metrics.sensor_counts.imu} 帧";
        }
        trialFilter.SelectionChanged+=(_,e)=>Filter();Filter();
        void Locate(){if(bench.SelectedItem is Frame f){Seek(Array.IndexOf(Data.frames,f));Select(0);}}
        bench.MouseDoubleClick+=(_,e)=>{if(ItemsControl.ContainerFromElement(bench,e.OriginalSource as DependencyObject) is DataGridRow)Locate();};
        Put(g,Bar(Row(T("   帧筛选  "),trialFilter,count),Row(Btn("定位所选帧",Locate,true),Btn("导出全部帧",SaveCsv))));
        Put(g,Card("逐帧记录",bench,T("时间相对首帧   ·   加速度 m/s²   ·   双击定位",12,Muted)),1);
        var errors=Btn("导出跳过记录",()=>Save("跳过的图像","txt",path=>File.WriteAllLines(path,Data.errors)));
        errors.IsEnabled=Data.errors.Length>0;
        Put(g,Bar(T($"   已跳过 {Data.rejected} 帧   ·   未收到或超时的 IMU 留空。图像时间与 IMU 时间需同源。",12,Muted),errors),2);
        return g;
    }
    internal sealed class Acquisition:Window {
        internal readonly Grid Body=GridOf("74 * 68","*");
        readonly ComboBox mode=Choice(new[]{"图像批量计算","实时监看文件夹","局域网 TCP 接收"});
        readonly ComboBox location=Choice(new[]{"给定速度","输入里程","固定帧间距"});
        readonly TextBox folder=Field(""),timeline=Field(""),imu=Field(""),ip=Field("127.0.0.1"),port=Field("48210"),
            fps=Field("5"),speed=Field("150"),start=Field("0"),step=Field("30"),diameter=Field("100"),
            scale=Field("7.5"),offset=Field("-150"),band=Field("85"),cx=Field(""),cy=Field("");
        readonly TextBlock status=T("等待开始",14,Accent,true),counts=T("有效 0  ·  跳过 0  ·  IMU 0",13,Muted),
            reading=T("首帧计算完成后显示预览",14,Muted),message=T("",12,Muted),guide=T("",12,Muted);
        readonly Image preview=new Image{Stretch=Stretch.Uniform};
        readonly Button run,finish,review;
        readonly StackPanel setup=new StackPanel{Margin=new Thickness(0,0,18,0)};
        readonly Grid files=GridOf("42 42 42"),network=GridOf("42 84");
        CancellationTokenSource cancel;
        int synced;
        DateTime lastPaint;
        public Scan Result;
        static TextBox Field(string value)=>new TextBox{Text=value,MinWidth=52,Height=30,Background=B(Bg),Foreground=B(Ink),
            Padding=new Thickness(7,3,7,3),BorderBrush=B(Line),VerticalContentAlignment=VerticalAlignment.Center,
            Margin=new Thickness(4,0,4,0),VerticalAlignment=VerticalAlignment.Center};
        static Grid PairFields(string label,UIElement one,string label2,UIElement two){
            var g=GridOf("40","105 * 103 *");
            Put(g,T(label,12.5));Put(g,one,0,1);Put(g,T("  "+label2,12.5),0,2);Put(g,two,0,3);return g;
        }
        static Grid Entry(string label,TextBox field,Action choose){
            var g=GridOf("42","105 * 66");Put(g,T(label,12.5));Put(g,field,0,1);Put(g,Btn("浏览",choose),0,2);return g;
        }
        void PickFile(TextBox box){
            var d=new OpenFileDialog{Filter="CSV 表格|*.csv"};
            if(d.ShowDialog(this)==true)box.Text=d.FileName;
        }
        void PickFolder(){
            using(var d=new System.Windows.Forms.FolderBrowserDialog{Description="选择 JPG、PNG 或 BMP 所在文件夹",ShowNewFolderButton=false}){
                if(d.ShowDialog()!=System.Windows.Forms.DialogResult.OK)return;
                UseFolder(d.SelectedPath);
            }
        }
        internal void UseFolder(string path){
            folder.Text=path;timeline.Text="";imu.Text="";
            string camera=Path.GetDirectoryName(path);
            if(camera==null||!Path.GetFileName(path).Equals("images",StringComparison.OrdinalIgnoreCase))return;
            string stamps=Path.Combine(camera,"timestamps.csv");
            if(!File.Exists(stamps))return;
            timeline.Text=stamps;
            string parent=Path.GetDirectoryName(camera);
            if(parent==null)return;
            string csv=Path.Combine(parent,"imu","imu.csv");
            if(File.Exists(csv))imu.Text=csv;
        }
        void Head(string label){
            var t=T(label,14,Accent,true);t.Margin=new Thickness(0,13,0,5);setup.Children.Add(t);
        }
        public Acquisition(Main owner){
            Owner=owner;Title="3D scaner   /   新建检测";Icon=owner.Icon;Resources=owner.Resources;
            Width=Math.Min(1140,SystemParameters.WorkArea.Width*.95);Height=Math.Min(790,SystemParameters.WorkArea.Height*.96);
            WindowStartupLocation=WindowStartupLocation.CenterOwner;MinWidth=930;MinHeight=590;
            FontFamily=owner.FontFamily;FontSize=13;Background=B(Bg);Foreground=B(Ink);
            Content=new Border{Padding=new Thickness(25,0,25,0),Background=B(Bg),Child=Body};
            Put(Body,Divide(Bar(T("新建管道检测",22,Ink,true),T("输入已去畸变的环光图像   /   仅支持单向前进",12,Muted)),bottom:true));
            var main=GridOf("*","1.1* 1*");
            Put(Body,main,1);
            Put(main,new ScrollViewer{Content=setup,VerticalScrollBarVisibility=ScrollBarVisibility.Auto});
            Head("01    选择输入");
            var selector=GridOf("40","105 *");Put(selector,T("接收方式"));Put(selector,mode,0,1);setup.Children.Add(selector);
            Put(files,Entry("图像文件夹",folder,PickFolder));
            Put(files,Entry("帧时间表 CSV",timeline,()=>PickFile(timeline)),1);
            Put(files,Entry("IMU CSV",imu,()=>PickFile(imu)),2);setup.Children.Add(files);
            Put(network,PairFields("本机 IPv4",ip,"端口",port));
            var nt=T("填写电脑在局域网中的 IPv4 地址。127.0.0.1 仅供本机测试。开始后接收一台设备的图像与同步数据，断开连接自动结算。仅在可信局域网使用。",12,Muted);
            nt.TextWrapping=TextWrapping.Wrap;Put(network,nt,1);setup.Children.Add(network);
            guide.TextWrapping=TextWrapping.Wrap;guide.Margin=new Thickness(0,6,0,0);setup.Children.Add(guide);
            Head("02    轴向定位");
            setup.Children.Add(PairFields("位置来源",location,"起点 mm",start));
            setup.Children.Add(PairFields("速度 mm/s",speed,"帧率 Hz",fps));
            setup.Children.Add(PairFields("帧间距 mm",step,"内径 mm",diameter));
            Head("03    环光标定     ρ = a × R + b");
            setup.Children.Add(PairFields("a  像素/mm",scale,"b  像素",offset));
            setup.Children.Add(PairFields("中心 X  像素",cx,"中心 Y  像素",cy));
            setup.Children.Add(PairFields("搜索半宽 px",band,"中心留空",T("使用图像中心",12,Muted)));
            var tips=T("预填值来自仿真。实拍前请按设备标定填写。IMU 用于同步复核，不单独推算里程。",12,Muted);
            tips.TextWrapping=TextWrapping.Wrap;tips.Margin=new Thickness(0,8,4,10);setup.Children.Add(tips);
            var monitor=GridOf("52 * 52 38 78");monitor.Margin=new Thickness(22,0,0,0);
            Put(monitor,Bar(T("环光检测预览",15,Ink,true),status));
            Put(monitor,new Border{Background=B("#101C29"),Child=preview},1);
            Put(monitor,reading,2);Put(monitor,counts,3);
            message.TextWrapping=TextWrapping.Wrap;Put(monitor,message,4);
            Put(main,Divide(monitor,left:true),0,1);
            run=Btn("开始检测",Start,true);finish=Btn("停止并结算",()=>cancel?.Cancel());finish.IsEnabled=false;
            review=Btn("查看结果  →",()=>DialogResult=true,true);review.IsEnabled=false;
            Put(Body,Divide(Bar(T("单次上限 5,000 帧或 512 MiB 图像   ·   可停止后保留有效帧",12,Muted),Row(run,finish,review)),top:true),2);
            mode.SelectionChanged+=(_,e)=>Update();location.SelectionChanged+=(_,e)=>Update();timeline.TextChanged+=(_,e)=>Update();Update();
            Closing+=(_,e)=>{if(cancel!=null){cancel.Cancel();e.Cancel=true;status.Text="正在结算";}
                else if(Result!=null&&DialogResult!=true&&MessageBox.Show(this,"关闭会丢弃本轮检测结果，是否关闭？","新建检测",MessageBoxButton.YesNo)!=MessageBoxResult.Yes)e.Cancel=true;};
        }
        internal void Update(){
            bool tcp=mode.SelectedIndex==2;
            network.Visibility=tcp?Visibility.Visible:Visibility.Collapsed;files.Visibility=tcp?Visibility.Collapsed:Visibility.Visible;
            fps.IsEnabled=!tcp&&timeline.Text.Trim()=="";
            speed.IsEnabled=location.SelectedIndex==0;step.IsEnabled=location.SelectedIndex==2;
            start.IsEnabled=location.SelectedIndex!=1||!tcp;
            guide.Text=tcp?"图像时间戳必填。可随帧附带六轴 IMU 与 z_mm。":
                "按文件名自然顺序读取。两份 CSV 均可选；未指定时间表时按帧率计时。"+(mode.SelectedIndex==1?"开始后也处理已有文件，请使用新目录。":"");
        }
        CaptureOptions Read(){
            double Num(TextBox box,double fallback=0)=>box.IsEnabled?SensorIndex.Number(box.Text.Trim()):fallback;
            bool tcp=mode.SelectedIndex==2;
            var o=new CaptureOptions{Mode=mode.SelectedIndex,PositionMode=location.SelectedIndex,Folder=folder.Text.Trim(),
                Timeline=tcp?"":timeline.Text.Trim(),Imu=tcp?"":imu.Text.Trim(),Address=ip.Text.Trim(),Port=tcp?int.Parse(port.Text):48210,
                Speed=Num(speed,150),Step=Num(step,30),Start=Num(start),Fps=Num(fps,5),Diameter=Num(diameter),Scale=Num(scale),
                Offset=Num(offset),Band=Num(band),Cx=cx.Text.Trim()==""?(double?)null:Num(cx),Cy=cy.Text.Trim()==""?(double?)null:Num(cy)};
            if(o.Port<1||o.Port>65535)throw new InvalidDataException("端口应为 1 至 65535。");
            o.Check();return o;
        }
        internal void Preview(Job job,Frame f,string text){
            counts.Text=$"有效 {job.Frames.Count}   ·   跳过 {job.Rejected}   ·   IMU {synced}   ·   {job.Bytes/1048576.0:F1} MiB";
            message.Text=text;
            if(f==null)return;
            var camera=job.Engine.Camera;
            var drawing=new DrawingVisual();
            int height=Math.Max(1,(int)Math.Round(800.0*camera.height/camera.width));
            double factor=800.0/camera.width;
            using(var dc=drawing.RenderOpen()){
                using(var ms=new MemoryStream(f.Jpeg))dc.DrawImage(Scan.Decode(ms,800),new Rect(0,0,800,height));
                Point Ring(int k){
                    double angle=Math.PI*k/360;
                    return new Point((camera.cx+f.Rho[k%720]*Math.Cos(angle))*factor,(camera.cy+f.Rho[k%720]*Math.Sin(angle))*factor);
                }
                PathLine(dc,721,Ring,"#67F8DD",1.25);
                foreach(var d in f.detections){
                    var pt=Ring((int)Math.Round(d.theta_deg*2));
                    dc.DrawEllipse(null,new Pen(Brushes.White,2),pt,11,11);
                    dc.DrawEllipse(B(d.amplitude_mm>0?"#FFB740":"#479AFF"),null,pt,5,5);
                }
            }
            var bitmap=new RenderTargetBitmap(800,height,96,96,PixelFormats.Pbgra32);bitmap.Render(drawing);preview.Source=bitmap;
            message.Text=text+"    ·    "+f.t_s.ToString("F3")+" s"+(f.hasImu?$"    ·    IMU  {f.imu.ax:F2} / {f.imu.ay:F2} / {f.imu.az:F2} m/s²":"    ·    无同步 IMU");
            reading.Text=$"z {f.z_est_mm:F1} mm     |Δr| {f.peak_mm:F3} mm     环线 {f.coverage:P1}     候选 {f.Candidates}";
        }
        internal void DisplayTest(Job job,bool tcp){
            mode.SelectedIndex=tcp?2:0;location.SelectedIndex=1;
            folder.Text=job.Options.Folder;timeline.Text=job.Options.Timeline;imu.Text=job.Options.Imu;
            synced=job.Frames.Count(f=>f.hasImu);
            status.Text=tcp?"接收示例":"批量示例";
            Preview(job,job.Frames[22],"仿真图像预览    /    "+job.Frames[22].origin);
        }
        async void Start(){
            CaptureOptions o;
            try{o=Read();}catch(Exception ex){message.Text=ex.Message;return;}
            if(Result!=null&&MessageBox.Show(this,"新一轮检测将替换本窗口尚未保存的结果，继续吗？","新建检测",MessageBoxButton.YesNo)!=MessageBoxResult.Yes)return;
            setup.IsEnabled=run.IsEnabled=review.IsEnabled=false;finish.IsEnabled=true;
            cancel=new CancellationTokenSource();var token=cancel.Token;
            Result=null;lastPaint=DateTime.MinValue;synced=0;preview.Source=null;
            var job=new Job(o);status.Text=o.Mode==0?"计算中":"接收中";reading.Text="等待有效环光图像";Preview(job,null,"");
            string reason="";
            try{
                await Task.Run(()=>new Inputs(job,token,(f,text)=>{
                    if(f?.hasImu==true)synced++;
                    if((DateTime.UtcNow-lastPaint).TotalMilliseconds<100)return;
                    lastPaint=DateTime.UtcNow;Dispatcher.Invoke(()=>Preview(job,f,text));
                }).Run());
            }catch(Exception ex){if(!token.IsCancellationRequested)reason=ex.Message;}
            try{
                if(job.Frames.Count>0){
                    Result=await Task.Run(()=>job.Finish());review.IsEnabled=true;
                    status.Text=reason!=""?"部分完成":token.IsCancellationRequested?"已停止":"已完成";
                }else status.Text="无有效帧";
                string note=reason!=""?reason:job.Rejected>0?job.Errors.Last():Result==null?"未收到可计算图像。":$"合并候选 {Result.defects.Length} 处。点击“查看结果”进入回放，再选择“保存任务”。";
                Preview(job,job.Frames.LastOrDefault(),note);
                message.Text=note;
            }catch(Exception ex){message.Text=ex.Message;status.Text="结算失败";}
            finally{cancel.Dispose();cancel=null;finish.IsEnabled=false;setup.IsEnabled=run.IsEnabled=true;Update();}
        }
    }
}
}
