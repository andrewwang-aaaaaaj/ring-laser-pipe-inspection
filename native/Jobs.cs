using System;
using System.IO;
using System.Linq;
using System.Collections.Generic;
using System.IO.Compression;
using System.Runtime.Serialization.Json;
using System.Security.Cryptography;
using System.Text;
using System.Globalization;

namespace Scaner {
internal sealed class CaptureOptions {
    public int Mode;
    public string Folder="",Timeline="",Imu="",Address="127.0.0.1";
    public int Port=48210;
    public double Fps=5,Speed=150,Start=0,Diameter=100,Scale=7.5,Offset=-150,Band=85;
    public double? Cx,Cy;
    public int PositionMode;
    public double Step=30;
    public bool UseDistance=>PositionMode==1;
    public string Source=>Mode==0?"批量图像":Mode==1?"目录实时接收":"TCP 实时接收";
    public void Check(){
        if(!(Diameter>0&&Diameter<=10000&&Scale>=.01&&Scale<=10000&&Math.Abs(Offset)<100000&&Band>=5&&Band<=1000))
            throw new InvalidDataException("检查内径、标定系数和搜索半宽（5–1000 px）。");
        if(!(Step>0&&Step<=1e6&&Fps>0&&Fps<=1000&&Speed>0&&Speed<100000&&Math.Abs(Start)<1e9))
            throw new InvalidDataException("帧率与速度必须为正，请检查起点。");
        if(Mode!=2&&!Directory.Exists(Folder))throw new InvalidDataException("请选择图像目录。");
        if(Mode!=2&&UseDistance&&Timeline=="")throw new InvalidDataException("使用里程时请选择含 z_est_mm 或 distance_m 的时间表。");
    }
}
internal sealed class Job {
    internal readonly CaptureOptions Options;
    internal readonly RingEngine Engine;
    internal readonly List<Frame> Frames=new List<Frame>();
    internal readonly List<string> Errors=new List<string>();
    public long Bytes;
    public int Seen,Rejected;
    double? origin;
    double prevTime=double.NegativeInfinity,prevZ=double.NegativeInfinity;
    public Job(CaptureOptions options){Options=options;Engine=new RingEngine(options);}
    public void Reject(string message){Rejected++;if(Errors.Count<5000)Errors.Add(message);}
    public Frame Add(byte[] data,string name,double stamp,Sensors imu,double? position){
        if(Frames.Count>=5000||Bytes+data.Length>536870912)throw new InvalidOperationException("已到达单任务容量，请结束并保存后分段采集。");
        if(!Scan.Finite(stamp)||stamp<=prevTime)throw new InvalidDataException("时间戳须严格递增。");
        if(Options.UseDistance&&!position.HasValue)throw new InvalidDataException("当前帧缺少里程。");
        origin=origin??stamp;
        double t=stamp-origin.Value;
        double z=Options.UseDistance?position.Value:Options.Start+(Options.PositionMode==2?Seen*Options.Step:t*Options.Speed);
        if(!Scan.Finite(z)||Math.Abs(z)>1e10||z<=prevZ)throw new InvalidDataException("只支持沿正方向递增的轴向位置。");
        double speed=Options.PositionMode!=0?(Frames.Count>0?(z-prevZ)/(stamp-prevTime):0):Options.Speed;
        Frame frame=Engine.Process(data,name,t,z,imu,speed);
        prevZ=z;prevTime=stamp;Frames.Add(frame);Bytes+=data.Length;return frame;
    }
    static Feature[] Merge(List<Frame> frames){
        var groups=new List<Feature>();var last=new List<double>();
        foreach(var f in frames){
            foreach(var x in f.detections){
                int best=-1;double angle=12.00001;
                for(int j=groups.Count-1;j>=0;j--){
                    var other=groups[j];
                    if(other.kind!=x.kind||last[j]>=x.z_mm||x.z_mm-last[j]>80)continue;
                    double d=Math.Abs(Scan.Diff(x.theta_deg,other.theta_deg));
                    if(d<angle){angle=d;best=j;}
                }
                var y=new Feature{kind=x.kind,z_mm=x.z_mm,theta_deg=x.theta_deg,amplitude_mm=x.amplitude_mm,width_deg=x.width_deg,confidence=x.confidence,frame_count=1};
                if(best<0){groups.Add(y);last.Add(x.z_mm);}
                else{
                    var old=groups[best];last[best]=x.z_mm;old.frame_count++;
                    if(Math.Abs(x.amplitude_mm)>Math.Abs(old.amplitude_mm)){
                        y.frame_count=old.frame_count;groups[best]=y;
                    }
                }
            }
        }
        var list=groups.OrderBy(g=>g.z_mm).ToArray();
        for(int i=0;i<list.Length;i++)list[i].id="D"+(i+1).ToString("000");
        return list;
    }
    public Scan Finish(){
        if(Frames.Count==0)throw new InvalidDataException("没有可用环光帧。");
        var o=Options;
        var a=new Scan{version=3,name=o.Source,positionSource=new[]{"给定速度","输入里程","固定帧距"}[o.PositionMode],searchBand=o.Band,
            stepMm=o.Step,rateHz=o.Fps,speedMm=o.Speed,rays=720,frames=Frames.ToArray(),defects=Merge(Frames),rejected=Rejected,errors=Errors.ToArray(),
            meta=new Meta{gt_defects=new Feature[0],camera=Engine.Camera,pipe=new Pipe{radius_mm=o.Diameter/2,length_mm=Frames.Last().z_est_mm-Frames.First().z_est_mm},
                cone=new Cone{rho_per_mm=o.Scale,rho_offset_px=o.Offset}},
            metrics=new Metrics{point_count=Frames.Count*720,sensor_counts=new Counts{imu=Frames.Count(f=>f.hasImu)}}};
        using(var sha=SHA256.Create()){
            foreach(var frame in Frames)sha.TransformBlock(frame.Jpeg,0,frame.Jpeg.Length,null,0);
            sha.TransformFinalBlock(new byte[0],0,0);
            a.fingerprint=BitConverter.ToString(sha.Hash).Replace("-","").ToLowerInvariant();
        }
        a.metrics.detected_count=a.defects.Length;a.Complete();return a;
    }
}
public partial class Scan {
    internal static bool Finite(double n)=>!double.IsNaN(n)&&!double.IsInfinity(n);
    internal void Complete(){
        trials=new Trial[0];errors=errors??new string[0];
        imu=odom=null;
        BuildLedger();Map=Plots.Heat(this);Image(0);
    }
    internal void SaveJob(string path){
        if(!Job)throw new InvalidOperationException("仅检测任务支持保存。");
        string temp=path+"."+Guid.NewGuid().ToString("N")+".tmp";
        try{
            using(var stream=File.Open(temp,FileMode.CreateNew))
            using(var zip=new ZipArchive(stream,ZipArchiveMode.Create)){
                var ser=new DataContractJsonSerializer(typeof(Scan),new DataContractJsonSerializerSettings{MaxItemsInObjectGraph=3000000});
                using(var metaStream=new MemoryStream()){
                    ser.WriteObject(metaStream,this);
                    if(metaStream.Length>16*1024*1024)throw new InvalidDataException("任务记录超过 16 MiB，请分段保存。");
                    metaStream.Position=0;
                    using(var dst=zip.CreateEntry("scan.json").Open())metaStream.CopyTo(dst);
                }
                using(var dst=zip.CreateEntry("profiles.bin").Open()){
                    var buf=new byte[rays*4];
                    foreach(var f in frames)foreach(var values in new[]{f.R,f.Rho,f.D,f.Truth}){
                        Buffer.BlockCopy(values,0,buf,0,buf.Length);dst.Write(buf,0,buf.Length);
                    }
                }
                for(int i=0;i<frames.Length;i++)using(var dst=zip.CreateEntry("frames/"+i+".jpg",CompressionLevel.NoCompression).Open()){
                    var b=frames[i].Jpeg;dst.Write(b,0,b.Length);
                }
            }
            if(File.Exists(path))File.Replace(temp,path,null);else File.Move(temp,path);
        }finally{if(File.Exists(temp))File.Delete(temp);}
    }
}
}
