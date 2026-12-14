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
            string file=args.Length==1?args[0]:null;
            var w=file==null?new Scaner.Main():new Scaner.Main(Scan.Load(file),file);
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
    internal void Verify(string folder){
        void Check(bool ok,string why){if(!ok)throw new InvalidDataException(why);}
        void Capture(string name){
            UpdateLayout();
            var bmp=new RenderTargetBitmap((int)root.ActualWidth+24,(int)root.ActualHeight,96,96,PixelFormats.Pbgra32);
            bmp.Render((Border)Content);
            var enc=new PngBitmapEncoder();enc.Frames.Add(BitmapFrame.Create(bmp));
            using(var fs=File.Create(Path.Combine(folder,name+".png")))enc.Save(fs);
        }
        Check(Data==null&&pages==null&&plots.Count==0&&slider==null&&play==null,"empty startup");
        Check(!typeof(Scan).Assembly.GetManifestResourceNames().Any(n=>n.EndsWith(".rscan")),"embedded scan");
        Capture("welcome");
        Width=1000;Height=650;Capture("welcome-small");
        Width=1460;Height=940;
        if(Directory.Exists(Path.Combine(folder,"input")))TestJobs(folder);
        var file=Path.Combine(folder,"sample.rscan");
        if(File.Exists(file)){
            var replay=new Main(Scan.Load(file),file){Opacity=0,ShowInTaskbar=false,Width=1460,Height=940,Left=-3500,WindowStartupLocation=WindowStartupLocation.Manual};
            replay.Show();replay.VerifyReplay(folder);replay.Close();
        }
        Check(Data==null&&plots.Count==0&&!clock.IsEnabled,"remains idle");
        File.WriteAllText(Path.Combine(folder,"verified.txt"),"Empty start, no embedded data, idle after closing tasks.");
    }
    void VerifyReplay(string folder){
        void Check(bool ok,string why){if(!ok)throw new InvalidDataException(why);}
        void Capture(string name){
            UpdateLayout();
            var bmp=new RenderTargetBitmap((int)root.ActualWidth+24,(int)root.ActualHeight,96,96,PixelFormats.Pbgra32);
            bmp.Render((Border)Content);
            var enc=new PngBitmapEncoder();enc.Frames.Add(BitmapFrame.Create(bmp));
            using(var fs=File.Create(Path.Combine(folder,name+".png")))enc.Save(fs);
        }
        Check(Index==0,"start at first frame");
        for(int k=0;k<pages.Length;k++){Select(k);Capture("page"+k);}
        Check(AppDomain.CurrentDomain.GetAssemblies().All(a=>!a.GetName().Name.Contains("WebView")),"WebView");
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
        Seek(first);SetMode(0);Width=1000;Height=650;
        Select(0);Capture("compact");Select(1);Capture("compact-profile");Select(3);Capture("compact-bench");
        foreach(int k in new[]{0,2,3})Csv(Path.Combine(folder,"out"+k+".csv"),k);
        Report(Path.Combine(folder,"report.pdf"));
        Check(!Theme.PrintPalette,"print palette");
        File.WriteAllText(Path.Combine(folder,"replay.txt"),$"Frames {Last+1}, rays {Data.rays}, matches {Data.Ledger.Count(r=>r.Status=="匹配")}, trials {Data.trials.Length}, first frame {first+1}, external replay");
    }
}
}
