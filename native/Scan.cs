using System;
using System.IO;
using System.IO.Compression;
using System.Linq;
using System.Collections.Generic;
using System.Runtime.Serialization.Json;
using System.Windows.Media.Imaging;
using System.Reflection;

[assembly: AssemblyTitle("3D scaner · 管道检测")]
[assembly: AssemblyVersion("2.2.0.0")]
[assembly: AssemblyProduct("3D scaner")]
namespace Scaner {
public class Feature {
    public string id,kind;
    public double theta_deg,z_mm,amplitude_mm,width_deg,confidence;
    public int frame_count;
    public string Label => Scan.Kind(kind);
}
public class Camera { public int width,height; public double fx,fy,cx,cy; }
public class Cone { public double half_angle_deg,cone_radius_mm,camera_to_cone_mm,rho_per_mm,rho_offset_px; }
public class Pipe { public double radius_mm,length_mm,ovality_mm; }
public class Meta { public Pipe pipe; public Camera camera; public Cone cone; public Feature[] gt_defects; }
public class Counts { public int imu,odom; }
public class Metrics { public double delta_mae_mm,delta_rmse_mm; public int point_count,detected_count; public Counts sensor_counts; }
public class Sensors { public double ax,ay,az,gx,gy,gz,vx_mps,yaw_rad,distance_m,left_vel_mps,right_vel_mps; }
public class Series { public double[] t_s,ax,ay,az,vx_mps,left_vel_mps,right_vel_mps; }
public class Frame {
    public string origin;
    public bool hasImu;
    public double coverage,threshold;
    public string FileName=>origin;
    public double Time=>t_s;
    public double Position=>z_est_mm;
    public double Peak=>peak_mm;
    public int Candidates=>detections.Length;
    public string Coverage=>coverage.ToString("P1");
    public string Sensor=>hasImu?"同步":"—";
    public double? Ax=>hasImu?(double?)imu.ax:null;
    public double? Ay=>hasImu?(double?)imu.ay:null;
    public double? Az=>hasImu?(double?)imu.az:null;
    public double t_s,z_est_mm,z_true_mm,peak_mm;
    public Feature[] detections;
    public Sensors imu,odom;
    internal float[] R,Rho,D,Truth;
    internal byte[] Jpeg;
}
public class Trial {
    public int trial,detected,located,n_det;
    public string defect,kind_detected,error;
    public double radius_mm,theta_true,z_true,amp_true,ovality_mm;
    public double? theta_det,amp_det,theta_err,amp_err;
    public int Group => trial+1;
    public string Type => Scan.Kind(defect);
    public string Found => Scan.Kind(kind_detected);
    public string Status => detected==1 ? "匹配" : located==1 ? "类型不符" : n_det==0 ? "未检出" : "角度超限";
    public double Diameter => radius_mm*2;
    public double TrueAngle => theta_true;
    public double TrueZ => z_true;
    public double TrueAmp => amp_true;
    public double? Angle => theta_det;
    public double? Amp => amp_det;
    public double? AngleErr => theta_err;
    public double? AmpErr => amp_err;
}
public class Record {
    public Feature GT, Det;
    public bool Review;
    public string No {get;set;}
    public int FrameNo {get;set;}
    public string Category => (GT??Det).kind;
    public string Type => Scan.Kind(Category);
    public string Found => Det?.Label??"—";
    public string Status => Review?"待复核":GT==null?"误检":Det==null?"漏检":GT.kind==Det.kind?"匹配":"类型不符";
    public double? TrueZ => GT?.z_mm;
    public double? TrueAngle => GT?.theta_deg;
    public double? TrueAmp => GT?.amplitude_mm;
    public double? Z => Det?.z_mm;
    public double? Angle => Det?.theta_deg;
    public double? Amp => Det?.amplitude_mm;
    public double? AngleErr => GT==null||Det==null ? (double?)null : Scan.Diff(Det.theta_deg,GT.theta_deg);
    public double? AmpErr => Amp-TrueAmp;
    public int? Count => Det?.frame_count;
    public double? Score => Det?.confidence;
}
public partial class Scan {
    public bool Job=>version==3;
    public string positionSource;
    public int rejected;
    public double searchBand,stepMm,rateHz,speedMm;
    public string[] errors;
    public int version,rays;
    public string name,fingerprint;
    public Meta meta;
    public Metrics metrics;
    public Frame[] frames;
    public Feature[] defects;
    public Trial[] trials;
    public Series imu,odom;
    internal List<Record> Ledger;
    internal int[] Stops;
    internal BitmapSource Map;
    readonly Dictionary<int,BitmapSource> cache = new Dictionary<int,BitmapSource>();
    public static string Kind(string s) => s=="bump"?"凸起":s=="dent"?"凹陷":s=="step"?"台阶":"—";
    public static double Diff(double a,double b) => (a-b+540)%360-180;
    public int Nearest(double z) {
        int best=0;
        for(int i=1;i<frames.Length;i++)
            if(Math.Abs(frames[i].z_est_mm-z)<Math.Abs(frames[best].z_est_mm-z)) best=i;
        return best;
    }
    public static Stream Asset(string key) => typeof(Scan).Assembly.GetManifestResourceStream(key);
    static byte[] Get(ZipArchive zip,string key,int limit) {
        var e=zip.GetEntry(key);
        if(e==null||e.Length>limit)throw new InvalidDataException("数据缺失或过大 · "+key);
        using(var stream=e.Open())using(var r=new BinaryReader(stream)){
            byte[] bytes=r.ReadBytes((int)e.Length);
            if(bytes.Length!=e.Length)throw new EndOfStreamException();
            return bytes;
        }
    }
    public static Scan Load(string file=null) {
        using(Stream src=file==null?Asset("demo.rscan"):File.OpenRead(file))
        using(var zip=new ZipArchive(src,ZipArchiveMode.Read)){
            var data=Get(zip,"scan.json",16*1024*1024);
            var ser=new DataContractJsonSerializer(typeof(Scan),new DataContractJsonSerializerSettings{MaxItemsInObjectGraph=3000000});
            var a=(Scan)ser.ReadObject(new MemoryStream(data));
            if((a.version!=2&&!a.Job)||a.rays<16||a.rays>4096||a.frames.Length<(a.Job?1:2)||a.frames.Length>5000||
               (long)a.rays*a.frames.Length>4000000||a.meta.pipe.radius_mm<=0||a.meta.camera.width<=0||
               a.meta.camera.height<=0||a.metrics.point_count!=a.frames.Length*a.rays)
                throw new InvalidDataException("扫描数据规格不匹配。");
            int size=a.frames.Length*a.rays*16;
            var profiles=Get(zip,"profiles.bin",size);
            if(profiles.Length!=size)throw new InvalidDataException("截面数据不完整。");
            int offset=0;
            long total=0;
            float[] Row(){
                var row=new float[a.rays];
                Buffer.BlockCopy(profiles,offset,row,0,a.rays*4);offset+=a.rays*4;
                if(row.Any(x=>float.IsNaN(x)||float.IsInfinity(x)))throw new InvalidDataException("截面中有无效值。");
                return row;
            }
            for(int i=0;i<a.frames.Length;i++){
                var f=a.frames[i];
                f.R=Row();f.Rho=Row();f.D=Row();f.Truth=Row();
                f.Jpeg=Get(zip,"frames/"+i+".jpg",8388608);
                total+=f.Jpeg.Length;
                if(total>536870912||f.detections==null||f.imu==null||f.odom==null||
                   i>0&&(f.t_s<=a.frames[i-1].t_s||f.z_est_mm<=a.frames[i-1].z_est_mm))
                    throw new InvalidDataException("仅支持轴向递增的扫描数据。");
            }
            if(a.Job){
                if(a.meta.cone==null||a.metrics.sensor_counts==null||a.meta.gt_defects?.Length!=0||a.defects==null||
                    a.frames.Any(f=>!Finite(f.t_s)||!Finite(f.z_est_mm)||f.coverage<0||f.coverage>1)||
                    a.defects.Concat(a.frames.SelectMany(f=>f.detections)).Any(f=>f==null||!(f.theta_deg>=0&&f.theta_deg<360)))
                    throw new InvalidDataException("任务数据不完整。");
                a.Complete();return a;
            }
            if (a.trials==null||a.defects==null||a.meta.gt_defects==null||a.metrics.sensor_counts==null||
                a.meta.cone==null||a.imu==null||a.odom==null||a.imu.t_s==null||a.odom.t_s==null||
                a.imu.t_s.Length<2||a.odom.t_s.Length<2||
                a.imu.t_s.Last()<=a.imu.t_s[0]||a.odom.t_s.Last()<=a.odom.t_s[0]||
                a.imu.ax?.Length!=a.imu.t_s.Length||a.imu.ay?.Length!=a.imu.t_s.Length||
                a.odom.vx_mps?.Length!=a.odom.t_s.Length||a.odom.left_vel_mps?.Length!=a.odom.t_s.Length||
                a.odom.right_vel_mps?.Length!=a.odom.t_s.Length||
                a.defects.Concat(a.meta.gt_defects).Concat(a.frames.SelectMany(f=>f.detections))
                    .Any(f=>f==null||!(f.theta_deg>=0 && f.theta_deg<=360))||a.trials.Any(t=>t==null))
                throw new InvalidDataException("缺少完整的标定、传感器或缺陷数据。");
            a.BuildLedger();
            a.Map=Plots.Heat(a);
            a.Image(0);
            return a;
        }
    }
    public static BitmapSource Decode(Stream stream,int width){
        var img=new BitmapImage();
        img.BeginInit();img.CacheOption=BitmapCacheOption.OnLoad;
        img.DecodePixelWidth=width;img.StreamSource=stream;img.EndInit();img.Freeze();return img;
    }
    public BitmapSource Image(int i){
        if(!cache.TryGetValue(i,out var result)){
            using(var input=new MemoryStream(frames[i].Jpeg))result=Decode(input,960);
            if(cache.Count>=10)cache.Remove(cache.Keys.First());
            cache[i]=result;
        }
        return result;
    }
    void BuildLedger(){
        Ledger=new List<Record>();
        var left=defects.ToList();int num=0;
        foreach(var g in meta.gt_defects){
            var match=left.Where(d=>Math.Abs(Diff(d.theta_deg,g.theta_deg))<=12 && Math.Abs(d.z_mm-g.z_mm)<=120)
                .OrderBy(d=>Math.Abs(Diff(d.theta_deg,g.theta_deg))+Math.Abs(d.z_mm-g.z_mm)/20).FirstOrDefault();
            if(match!=null)left.Remove(match);
            Ledger.Add(new Record{GT=g,Det=match,FrameNo=Nearest((match??g).z_mm)+1,No="GT-"+(++num).ToString("00")});
        }
        foreach(var d in left)Ledger.Add(new Record{Review=Job,Det=d,No=d.id,FrameNo=Nearest(d.z_mm)+1});
        Stops=defects.Select(d=>Nearest(d.z_mm)).Distinct().OrderBy(x=>x).ToArray();
    }
}
}
