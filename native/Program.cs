using System;
using System.IO;
using System.Linq;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Threading;
using System.Windows.Media;
using System.Windows.Media.Imaging;
using System.Globalization;
using System.Threading;
using System.Collections.Generic;

namespace Scaner {
internal static class Program {
    [STAThread]
    public static int Main(string[] args){
        Thread.CurrentThread.CurrentCulture=CultureInfo.InvariantCulture;
        string test=args.Length==2&&args[0]=="--verify"?args[1]:null;
        try{
            var app=new Application();
            Theme.Init(test!=null);
            string file=args.Length==1?args[0]:null;
            var w=new Scaner.Main(Scan.Load(file),file);
            if(test!=null){
                Directory.CreateDirectory(test);
                w.Opacity=0;w.ShowInTaskbar=false;w.WindowStartupLocation=WindowStartupLocation.Manual;
                w.Left=-3000;w.Top=0;w.Width=1460;w.Height=940;
                w.Loaded+=(_,e)=>w.Dispatcher.BeginInvoke(new Action(()=>{
                    try{w.Verify(test);app.Shutdown(0);}
                    catch(Exception ex){File.WriteAllText(Path.Combine(test,"error.txt"),ex.ToString());app.Shutdown(1);}
                }),DispatcherPriority.ApplicationIdle);
            }
            return app.Run(w);
        }catch(Exception ex){
            if(test!=null){Directory.CreateDirectory(test);File.WriteAllText(Path.Combine(test,"error.txt"),ex.ToString());}
            else MessageBox.Show(ex.Message,"3D scaner · 无法启动");
            return 1;
        }
    }
}
internal partial class Main {
    // A comparison of the actual WPF renderings, all at the same frame.
    static void Overview(string folder){
        var surface=new DrawingVisual();
        RenderOptions.SetBitmapScalingMode(surface,BitmapScalingMode.HighQuality);
        string[] descriptions={"图像、偏差、点云和信号均衡排列","左侧导航，浅色背景，方便查表",
            "三维点云占主视区，关键指标在左侧","放大环光画面，逐帧核对缺陷","加宽径向偏差与传感器曲线"};
        using(var d=surface.RenderOpen()){
            d.DrawRectangle(Theme.B("#E9EDF2"),null,new Rect(0,0,1920,984));
            for(int i=0;i<5;i++){
                int x=26+630*(i%3),y=25+470*(i/3);
                Theme.Text(d,$"0{i+1}    {Theme.Names[i]}",x,y,27,"#152A3B",0,true);
                Theme.Text(d,descriptions[i],x,y+41,19,"#405869");
                using(var fs=File.OpenRead(Path.Combine(folder,"style"+(i+1)+".png"))){
                    var bmp=Scan.Decode(fs,1200);
                    d.DrawImage(bmp,new Rect(x,y+82,606,606.0*bmp.PixelHeight/bmp.PixelWidth));
                }
            }
            Theme.Text(d,"3D scaner   /   2.2",1320,630,30,"#03695C",0,true);
            Theme.Text(d,"选择回放界面",1320,685,46,"#152A3B",0,true);
            Theme.Text(d,"右上角「界面」选择布局，或按 F6 依次切换。",1320,779,22,"#405869");
            Theme.Text(d,"软件会记住上次选择。",1320,819,22,"#405869");
        }
        var result=new RenderTargetBitmap(1920,984,96,96,PixelFormats.Pbgra32);
        result.Render(surface);
        var enc=new PngBitmapEncoder();enc.Frames.Add(BitmapFrame.Create(result));
        using(var output=File.Create(Path.Combine(folder,"comparison.png")))enc.Save(output);
    }
    internal void Verify(string folder){
        void Check(bool ok,string why){if(!ok)throw new InvalidDataException(why);}
        void Capture(string name){
            UpdateLayout();
            var bmp=new RenderTargetBitmap((int)root.ActualWidth+24,(int)root.ActualHeight,96,96,PixelFormats.Pbgra32);
            bmp.Render((Border)Content);
            var enc=new PngBitmapEncoder();enc.Frames.Add(BitmapFrame.Create(bmp));
            using(var fs=File.Create(Path.Combine(folder,name+".png")))enc.Save(fs);
        }
        for(int k=0;k<5;k++){
            Switch(k,false);UpdateLayout();
            Check(Index==Math.Min(22,Last)&&Theme.Layout==k,"theme");
            Capture("style"+(k+1));
            Select(1);Capture("profile"+(k+1));
            Select(2);Capture("ledger"+(k+1));Select(3);Capture("bench"+(k+1));Select(4);UpdateLayout();Select(0);
        }
        if(Directory.Exists(Path.Combine(folder,"input")))TestJobs(folder);
        Overview(folder);
        Switch(0,false);
        for(int k=0;k<pages.Length;k++){Select(k);Capture("page"+k);}
        Check(AppDomain.CurrentDomain.GetAssemblies().All(a=>!a.GetName().Name.Contains("WebView")),"WebView");
        if(File.Exists(Path.Combine(folder,"sample.rscan"))){
            var external=Scan.Load(Path.Combine(folder,"sample.rscan"));
            Check(external.frames.Length==Data.frames.Length && external.fingerprint==Data.fingerprint,"external");
        }
        Select(0);Seek(0);Jump(1);Check(Index>0,"jump");int first=Index;
        Jump(1);Jump(-1);Check(Index==first,"reverse");
        ToggleTruth();Check(!Truth,"GT");ToggleTruth();
        TogglePlay();Check(clock.IsEnabled,"play");Pause();
        foreach(int k in new[]{0,1,2}){SetMode(k);Capture("cloud"+k);}
        for(int i=0;i<=Last;i++){Seek(i);Check(Data.Image(i).PixelWidth>0,"camera");}
        for(int i=0;i<5;i++){
            ledgerFilter.SelectedIndex=i;trialFilter.SelectedIndex=i;
            if(i==4)Check(ledger.Items.Count==Data.Ledger.Count(r=>r.Status!="匹配"),"filter");
        }
        ledgerFilter.SelectedIndex=0;trialFilter.SelectedIndex=0;
        Check(ledger.Items.Count==Data.Ledger.Count&&bench.Items.Count==Data.trials.Length,"table");
        Seek(first);SetMode(1);ToggleTruth();speeds.SelectedIndex=2;
        ledgerFilter.SelectedIndex=1;trialFilter.SelectedIndex=2;
        var view=plots.First(p=>p.IsCloud);
        view.View=(.7,.2,1.4);
        TogglePlay();Switch(3,false);
        Check(Index==first && Mode==1 && !Truth && clock.IsEnabled && speeds.SelectedIndex==2,"playback after switch");
        Check(ledgerFilter.SelectedIndex==1 && trialFilter.SelectedIndex==2,"filters after switch");
        Check(plots.First(p=>p.IsCloud).View.Equals(view.View),"rotation after switch");
        Pause();ToggleTruth();speeds.SelectedIndex=1;
        ledgerFilter.SelectedIndex=0;trialFilter.SelectedIndex=0;plots.First(p=>p.IsCloud).Reset();
        SetMode(0);Width=1000;Height=650;
        for(int k=0;k<5;k++){
            Switch(k,false);Check(Index==first,"frame after switch");Capture("small"+(k+1));
        }
        Switch(0,false);
        Select(0);Capture("compact");Select(1);Capture("compact-profile");Select(3);Capture("compact-bench");
        foreach(int k in new[]{0,2,3})Csv(Path.Combine(folder,"out"+k+".csv"),k);
        Switch(1,false);
        Report(Path.Combine(folder,"report.pdf"));
        Check(Theme.Layout==1&&!Theme.PrintPalette,"print palette");
        File.WriteAllText(Path.Combine(folder,"verified.txt"),$"Frames {Last+1}, rays {Data.rays}, matches {Data.Ledger.Count(r=>r.Status=="匹配")}, trials {Data.trials.Length}, first frame {first+1}, 5 layouts, playback + filters + rotation preserved");
    }
}
}
