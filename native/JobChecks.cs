using System;
using System.Linq;
using System.IO;
using System.Net;
using System.Net.Sockets;
using System.Text;
using System.Threading;
using System.Threading.Tasks;
using System.Windows;
using System.Windows.Media;
using System.Windows.Media.Imaging;
namespace Scaner {
internal partial class Main {
    // Opt-in: the self-test directory contains input/ with a copy of the reference dataset.
    void TestJobs(string folder){
        void Require(bool ok,string why){if(!ok)throw new InvalidDataException(why);}
        void Shot(Window w,string name){
            w.UpdateLayout();var body=(FrameworkElement)w.Content;
            var bmp=new RenderTargetBitmap((int)body.ActualWidth,(int)body.ActualHeight,96,96,PixelFormats.Pbgra32);
            bmp.Render(body);var png=new PngBitmapEncoder();png.Frames.Add(BitmapFrame.Create(bmp));
            using(var dst=File.Create(Path.Combine(folder,name+".png")))png.Save(dst);
        }
        string rootDir=Path.Combine(folder,"input");
        var o=new CaptureOptions{Folder=Path.Combine(rootDir,"camera","images"),Imu=Path.Combine(rootDir,"imu","imu.csv"),
            Timeline=Path.Combine(rootDir,"camera","timestamps.csv"),PositionMode=1};
        var job=new Job(o);var watch=System.Diagnostics.Stopwatch.StartNew();
        new Inputs(job,CancellationToken.None,(f,s)=>{}).Run();
        var scan=job.Finish();watch.Stop();
        File.WriteAllText(Path.Combine(folder,"summary.txt"),$"Frames {scan.frames.Length}, dropped {job.Rejected}, IMU {scan.metrics.sensor_counts.imu}, candidates {scan.defects.Length}, duration {watch.Elapsed.TotalSeconds:F2} s\n"+string.Join("\n",job.Errors.Take(2)));
        Require(scan.defects.Length==10,"expected ten candidates");
        Require(job.Frames.Count==121&&job.Rejected==0&&scan.metrics.sensor_counts.imu==121,"batch");
        Require(Math.Abs(scan.frames.Last().z_est_mm-3720.1532)<.001,"distance");
        string output=Path.Combine(folder,"test.rscan");scan.SaveJob(output);
        var loaded=Scan.Load(output);
        Require(loaded.Job&&loaded.frames.Length==121&&loaded.Ledger.All(x=>x.Status=="待复核")&&loaded.frames[22].D.SequenceEqual(scan.frames[22].D),"roundtrip");
        Switch(1,false);
        var dialog=new Acquisition(this){Opacity=0,ShowInTaskbar=false,Width=1110,Height=770,WindowStartupLocation=WindowStartupLocation.Manual,Left=-3500};
        dialog.Show();dialog.DisplayTest(job,false);Shot(dialog,"batch");dialog.DisplayTest(job,true);Shot(dialog,"network");dialog.Close();
        var win=new Main(loaded){Opacity=0,ShowInTaskbar=false,Width=1440,Height=920,Left=-3400,WindowStartupLocation=WindowStartupLocation.Manual};
        win.Show();win.Seek(22);
        for(int i=0;i<5;i++){win.Select(i);Shot(win,"job"+i);}
        foreach(int k in new[]{0,2,3})win.Csv(Path.Combine(folder,"job"+k+".csv"),k);
        win.Report(Path.Combine(folder,"job.pdf"));
        win.Switch(3,false);win.Switch(1,false);win.Close();
        byte[] data=job.Frames[22].Jpeg;
        var fixedJob=new Job(new CaptureOptions{PositionMode=2,Step=15});
        fixedJob.Add(data,"a",0,null,null);fixedJob.Seen++;fixedJob.Add(data,"b",.3,null,null);
        Require(fixedJob.Frames[1].z_est_mm==15&&!fixedJob.Frames[0].hasImu,"step");
        var live=new Job(new CaptureOptions{Mode=1,Folder=Path.Combine(folder,"incoming"),Fps=10,Speed=120});
        Directory.CreateDirectory(live.Options.Folder);
        using(var token=new CancellationTokenSource(6000)){
            var task=Task.Run(()=>new Inputs(live,token.Token,(f,s)=>{if(live.Frames.Count==2)token.Cancel();}).Run());
            Thread.Sleep(150);
            File.WriteAllBytes(Path.Combine(live.Options.Folder,"img2.jpg"),data);
            File.WriteAllBytes(Path.Combine(live.Options.Folder,"img10.jpg"),data);
            task.GetAwaiter().GetResult();
        }
        Require(live.Frames.Count==2&&live.Frames[0].origin=="img2.jpg"&&live.Frames[1].z_est_mm==12,"watcher");
        var tcp=new Job(new CaptureOptions{Mode=2,Port=0,Speed=150});
        using(var token=new CancellationTokenSource(8000)){
            Task sender=null;
            var input=new Inputs(tcp,token.Token,(f,s)=>{
                if(!s.StartsWith("等待采集端"))return;
                sender=Task.Run(()=>{
                using(var client=new TcpClient("127.0.0.1",int.Parse(s.Split(':').Last())))
                using(var stream=client.GetStream()){
                    foreach(var t in new[]{"0","0.25","0.5"}){
                        var b=Encoding.ASCII.GetBytes($"{data.Length},{t},1,2,3,4,5,6\n");
                        stream.Write(b,0,b.Length);stream.Write(data,0,413);stream.Write(data,413,data.Length-413);
                    }
                }
                });
            });
            input.Run();sender.GetAwaiter().GetResult();
        }
        Require(tcp.Frames.Count==3&&tcp.Frames.Last().z_est_mm==75&&tcp.Frames[1].imu.gy==5,"tcp");
        bool blankRejected=false;
        var blank=new PngBitmapEncoder();
        blank.Frames.Add(BitmapFrame.Create(BitmapSource.Create(1280,720,96,96,PixelFormats.Gray8,null,new byte[1280*720],1280)));
        using(var ms=new MemoryStream()){
            blank.Save(ms);
            try{new Job(new CaptureOptions()).Add(ms.ToArray(),"blank",0,null,null);}catch(InvalidDataException){blankRejected=true;}
        }
        Require(blankRejected,"blank");
        var positions=new Job(new CaptureOptions{Mode=2,PositionMode=1});
        using(var stream=new MemoryStream()){
            var head=Encoding.ASCII.GetBytes($"{data.Length},0,98.5\n");stream.Write(head,0,head.Length);
            stream.Write(data,0,data.Length);stream.Position=0;
            new Inputs(positions,CancellationToken.None,(f,s)=>{}).ReadPackets(stream);
        }
        Require(positions.Frames[0].z_est_mm==98.5&&!positions.Frames[0].hasImu,"position without imu");
        var single=new Job(new CaptureOptions());single.Add(data,"one",0,null,null);
        var one=new Main(single.Finish()){Opacity=0,ShowInTaskbar=false,Left=-3400,WindowStartupLocation=WindowStartupLocation.Manual};
        one.Show();one.Select(1);Shot(one,"single");one.Close();
        try{new Inputs(tcp,CancellationToken.None,(f,s)=>{}).ReadPackets(new MemoryStream(Encoding.ASCII.GetBytes("99999999,1\n")));throw new Exception("size");}
        catch(InvalidDataException){}
        File.AppendAllText(Path.Combine(folder,"summary.txt"),"\nPassed: rscan, step, watcher, speed, TCP + IMU, single frame, blank rejection, oversize rejection");
    }
}
}
