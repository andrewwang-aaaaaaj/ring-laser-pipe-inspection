using System;
using System.Text;
using System.IO;
using System.Net;
using System.Net.Sockets;
using System.Globalization;
using System.Collections.Generic;
using System.Threading;
using System.Linq;
using System.Text.RegularExpressions;

namespace Scaner {
internal sealed class SensorIndex {
    internal class Row {
        public double Time;
        public double? Z;
        public Sensors Imu;
    }
    readonly Dictionary<string,Row> stamps=new Dictionary<string,Row>(StringComparer.OrdinalIgnoreCase);
    readonly List<Row> samples=new List<Row>();
    readonly CaptureOptions opt;
    public SensorIndex(CaptureOptions o){opt=o;Read();}
    public static double Number(string s){
        if(!double.TryParse(s,NumberStyles.Float,CultureInfo.InvariantCulture,out double n)||!Scan.Finite(n))
            throw new InvalidDataException("无效数字："+s.Substring(0,Math.Min(s.Length,28)));
        return n;
    }
    static string[] Fields(string line){
        var values=new List<string>();var current=new StringBuilder();bool quoted=false;
        for(int i=0;i<line.Length;i++){
            if(line[i]=='"'){
                if(quoted&&i+1<line.Length&&line[i+1]=='"'){current.Append('"');i++;}
                else quoted=!quoted;
            }else if(!quoted&&line[i]==','){values.Add(current.ToString().Trim());current.Clear();}
            else current.Append(line[i]);
        }
        if(quoted)throw new InvalidDataException("CSV 引号未闭合。");
        values.Add(current.ToString().Trim());return values.ToArray();
    }
    void Load(string file,bool isImu){
        if(string.IsNullOrWhiteSpace(file))return;
        using(var input=new FileStream(file,FileMode.Open,FileAccess.Read,FileShare.ReadWrite|FileShare.Delete))
        using(var reader=new StreamReader(input,Encoding.UTF8,true)){
            if(input.Length>67108864)throw new InvalidDataException("CSV 超过 64 MiB，请分段处理。");
            var header=Fields((reader.ReadLine()??"").ToLowerInvariant());
            int Col(string s)=>Array.IndexOf(header,s);
            bool ns=Col("stamp_ns")>=0;
            if(!ns&&Col("t_s")<0)throw new InvalidDataException("CSV 需要 t_s 或 stamp_ns 字段。");
            string line;
            while((line=reader.ReadLine())!=null){
                if(string.IsNullOrWhiteSpace(line))continue;
                var fields=Fields(line);
                string Get(string key){
                    int k=Col(key);
                    if(k<0||k>=fields.Length)throw new InvalidDataException("CSV 缺少字段 "+key);
                    return fields[k];
                }
                double Val(string key)=>Number(Get(key));
                var r=new Row{Time=ns?Val("stamp_ns")/1e9:Val("t_s")};
                if(isImu){
                    r.Imu=new Sensors{ax=Val("ax"),ay=Val("ay"),az=Val("az"),gx=Val("gx"),gy=Val("gy"),gz=Val("gz")};
                    samples.Add(r);
                }else{
                    if(opt.UseDistance)r.Z=Col("z_est_mm")>=0?Val("z_est_mm"):Val("distance_m")*1000+opt.Start;
                    string key=Path.GetFileName(Get("image"));
                    if(stamps.ContainsKey(key))throw new InvalidDataException("时间表重名："+key);
                    stamps[key]=r;
                }
            }
        }
    }
    public void Read(){
        stamps.Clear();samples.Clear();
        Load(opt.Timeline,false);Load(opt.Imu,true);
        samples.Sort((a,b)=>a.Time.CompareTo(b.Time));
    }
    public Row At(string name,int sequence){
        var row=new Row{Time=sequence/opt.Fps};
        if(opt.Timeline!=""&&!stamps.TryGetValue(name,out row))throw new InvalidDataException("时间表未找到 "+name);
        if(samples.Count==0)return row;
        double t=row.Time;
        if(opt.Timeline=="")t+=samples[0].Time;
        int lo=0,hi=samples.Count;
        while(lo<hi){int m=(lo+hi)/2;if(samples[m].Time<t)lo=m+1;else hi=m;}
        if(lo>0&&(lo==samples.Count||t-samples[lo-1].Time<=samples[lo].Time-t))lo--;
        row.Imu=Math.Abs(samples[lo].Time-t)<=.050001?samples[lo].Imu:null;
        return row;
    }
}
internal sealed class Inputs {
    readonly Job job;
    readonly CaptureOptions o;
    readonly CancellationToken stop;
    readonly Action<Frame,string> progress;
    public Inputs(Job target,CancellationToken token,Action<Frame,string> notify){
        job=target;o=job.Options;stop=token;progress=notify;
    }
    static string Key(string path)=>Regex.Replace(Path.GetFileName(path),@"\d+",m=>m.Value.PadLeft(24,'0'));
    static bool ImagePath(string path){
        switch(Path.GetExtension(path).ToLowerInvariant()){
            case ".jpg":case ".jpeg":case ".png":case ".bmp":return true;default:return false;
        }
    }
    void Consume(byte[] data,string name,SensorIndex.Row r){
        Frame f;
        try{f=job.Add(data,name,r.Time,r.Imu,r.Z);}
        catch(Exception ex)when(ex is InvalidDataException||ex is FileFormatException||ex is NotSupportedException||ex is ArgumentException||ex is System.Runtime.InteropServices.COMException){
            string error=name+" · "+ex.Message;job.Reject(error);progress(null,error);return;
        }
        progress(f,name);
    }
    public void Run(){
        o.Check();
        if(o.Mode==2){Tcp();return;}
        bool live=o.Mode==1;
        var sensors=new SensorIndex(o);
        var done=new HashSet<string>(StringComparer.OrdinalIgnoreCase);
        while(!stop.IsCancellationRequested){
            var list=Directory.EnumerateFiles(o.Folder).Where(f=>ImagePath(f)&&!done.Contains(f)).OrderBy(Key,StringComparer.OrdinalIgnoreCase).ToArray();
            if(!live&&list.Length==0)throw new InvalidDataException("目录内未找到 JPG、PNG 或 BMP 图像。");
            if(live&&list.Length>0){
                // Reload once per new image group so newly appended IMU rows are included.
                sensors.Read();
            }
            foreach(string path in list){
                if(stop.IsCancellationRequested)return;
                string name=Path.GetFileName(path);
                try{
                    var file=new FileInfo(path);
                    if(live&&(DateTime.UtcNow-file.LastWriteTimeUtc).TotalMilliseconds<200)break;
                    if(file.Length>8388608)throw new InvalidDataException("图像超过 8 MiB。");
                    var r=sensors.At(name,job.Seen);
                    byte[] bytes;
                    using(var stream=new FileStream(path,FileMode.Open,FileAccess.Read,FileShare.Read))
                    using(var br=new BinaryReader(stream))bytes=br.ReadBytes(8388609);
                    Consume(bytes,name,r);
                }catch(Exception ex)when(ex is IOException||ex is UnauthorizedAccessException||ex is InvalidDataException){
                    if(live&&ex is IOException&&File.Exists(path)&&(DateTime.UtcNow-File.GetLastWriteTimeUtc(path)).TotalSeconds<2)break;
                    string error=name+" · "+ex.Message;job.Reject(error);progress(null,error);
                }
                done.Add(path);job.Seen++;
                if(job.Seen>=10000)throw new InvalidOperationException("已读取 10000 个文件，请分段处理。");
            }
            if(!live)return;
            stop.WaitHandle.WaitOne(100);
        }
    }
    // One client, one job. Line in ASCII followed by the exact encoded image bytes.
    public void ReadPackets(Stream stream){
        var header=new StringBuilder();
        while(!stop.IsCancellationRequested){
            header.Clear();
            while(true){
                int b=stream.ReadByte();
                if(b<0){if(header.Length==0)return;throw new EndOfStreamException("数据头不完整。");}
                if(b==10)break;
                if(b!=13)header.Append((char)b);
                if(header.Length>512)throw new InvalidDataException("数据头过长。");
            }
            var h=header.ToString().Split(',');
            if(h.Length!=2&&h.Length!=3&&h.Length!=8&&h.Length!=9)
                throw new InvalidDataException("TCP 数据头应为字节数、秒时间戳、可选六轴 IMU 和可选 z_mm。");
            if(!int.TryParse(h[0],out int size)||size<1||size>8388608)throw new InvalidDataException("非法图像长度。");
            double Num(int i)=>SensorIndex.Number(h[i]);
            var row=new SensorIndex.Row{Time=Num(1)};
            if(h.Length>=8)row.Imu=new Sensors{ax=Num(2),ay=Num(3),az=Num(4),gx=Num(5),gy=Num(6),gz=Num(7)};
            if(h.Length==3||h.Length==9)row.Z=Num(h.Length-1);
            var bytes=new byte[size];int offset=0;
            while(offset<size){
                int n=stream.Read(bytes,offset,size-offset);
                if(n==0)throw new EndOfStreamException("图像传输中断。");offset+=n;
            }
            Consume(bytes,$"TCP_{job.Seen+1:000000}",row);job.Seen++;
            if(job.Seen>=10000)throw new InvalidOperationException("请分段采集。");
        }
    }
    void Tcp(){
        if(!IPAddress.TryParse(o.Address,out var ip)||ip.AddressFamily!=AddressFamily.InterNetwork||ip.Equals(IPAddress.Any))
            throw new InvalidDataException("请输入本机具体 IPv4 地址。");
        var server=new TcpListener(ip,o.Port);
        try{
            server.Start(1);progress(null,$"等待采集端连接 {server.LocalEndpoint}");
            while(!server.Pending())if(stop.WaitHandle.WaitOne(100))return;
            using(var client=server.AcceptTcpClient()){
                server.Stop();
                using(stop.Register(()=>client.Close())){
                    progress(null,"已连接 "+client.Client.RemoteEndPoint);
                    using(var stream=new BufferedStream(client.GetStream(),65536))ReadPackets(stream);
                }
            }
        }finally{server.Stop();}
    }
}
}
