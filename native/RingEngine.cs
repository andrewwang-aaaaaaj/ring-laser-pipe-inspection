using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Windows.Media;
using System.Windows.Media.Imaging;

namespace Scaner {
internal sealed class RingEngine {
    const int N=720;
    static readonly double[,] design=Basis();
    static double[,] Basis(){
        var b=new double[N,5];
        for(int i=0;i<N;i++){
            double a=i*Math.PI/360;
            b[i,0]=1;b[i,1]=Math.Cos(a);b[i,2]=Math.Sin(a);b[i,3]=Math.Cos(2*a);b[i,4]=Math.Sin(2*a);
        }
        return b;
    }
    static double Median(IEnumerable<double> source){
        var a=source.ToArray();Array.Sort(a);return (a[a.Length/2]+a[(a.Length-1)/2])/2;
    }
    static double[] Smooth(double[] a){
        var y=new double[N];var v=new double[5];
        for(int i=0;i<N;i++){
            for(int j=0;j<5;j++)v[j]=a[(i+j+N-2)%N];
            Array.Sort(v);y[i]=v[2];
        }
        return y;
    }
    // Fit a constant plus the first two harmonics, rejecting local radial outliers.
    static double[] Residual(double[] r,bool[] valid){
        var active=(bool[])valid.Clone();
        var d=new double[N];
        for(int pass=0;pass<6;pass++){
            var m=new double[5,6];
            for(int i=0;i<N;i++)if(active[i])
                for(int k=0;k<5;k++){
                    for(int j=0;j<5;j++)m[k,j]+=design[i,k]*design[i,j];
                    m[k,5]+=r[i]*design[i,k];
                }
            for(int k=0;k<5;k++){
                double pivot=m[k,k];
                if(Math.Abs(pivot)<1e-8)throw new InvalidDataException("基准拟合失败，请检查环线。");
                for(int j=k;j<=5;j++)m[k,j]/=pivot;
                for(int row=0;row<5;row++)if(row!=k){
                    double f=m[row,k];for(int j=k;j<=5;j++)m[row,j]-=f*m[k,j];
                }
            }
            for(int i=0;i<N;i++){
                d[i]=r[i];for(int k=0;k<5;k++)d[i]-=design[i,k]*m[k,5];
            }
            var current=d.Where((x,i)=>active[i]).ToArray();double mid=Median(current);
            double limit=Math.Max(1e-6,3.5*1.4826*Median(current.Select(x=>Math.Abs(x-mid))));
            var next=d.Select((x,i)=>valid[i]&&Math.Abs(x-mid)<=limit).ToArray();
            if(next.SequenceEqual(active)||next.Count(x=>x)<N/2)break;
            active=next;
        }
        return d;
    }
    static Feature[] Detect(double[] raw,bool[] valid,double z,out double threshold){
        var d=Smooth(raw);double mid=Median(d);
        double noise=1.4826*(Median(d.Select(v=>Math.Abs(v-mid)))+1e-6);
        threshold=Math.Max(.34,4*noise);
        var result=new List<Feature>();
        foreach(int sign in new[]{1,-1}){
            int start=0;
            while(start<N&&valid[start]&&sign*d[start]>threshold)start++;
            if(start==N)continue;
            for(int n=1;n<N;){
                int i=(n+start)%N;
                if(!valid[i]||d[i]*sign<=threshold){n++;continue;}
                int begin=n,peak=i;double sum=0,angle=0;
                while(n<N&&valid[i]&&d[i]*sign>threshold){
                    double w=Math.Pow(Math.Abs(d[i]),1.4);sum+=w;angle+=(start+n)*w;
                    if(d[i]*sign>d[peak]*sign)peak=i;
                    n++;i=(start+n)%N;
                }
                int Width(double fraction){
                    int count=1;
                    foreach(int dir in new[]{1,-1})for(int j=1;j<=N/2;j++){
                        int k=(peak+N+dir*j)%N;
                        if(!valid[k]||d[k]<fraction*d[peak])break;
                        count++;
                    }
                    return count;
                }
                result.Add(new Feature{kind=sign<0?"dent":Width(.8)>=.75*Width(.5)?"step":"bump",
                    theta_deg=(angle/sum*.5)%360,amplitude_mm=d[peak],z_mm=z,width_deg=.5*(n-begin-1),
                    confidence=Math.Min(.99,.55+.06*Math.Abs(d[peak])/noise),frame_count=1});
            }
        }
        return result.ToArray();
    }
    public Camera Camera;
    readonly CaptureOptions options;
    public RingEngine(CaptureOptions opt){options=opt;}
    public Frame Process(byte[] bytes,string file,double t,double z,Sensors imu,double v){
        if(bytes.Length==0||bytes.Length>8388608)throw new InvalidDataException("图像为空或超过 8 MiB。");
        BitmapSource img;
        using(var ms=new MemoryStream(bytes)){
            var decoder=BitmapDecoder.Create(ms,BitmapCreateOptions.IgnoreColorProfile,BitmapCacheOption.None);
            var src=decoder.Frames[0];
            int width=src.PixelWidth,height=src.PixelHeight;
            if(width<64||height<64||height>width*4||width>height*4||(long)width*height>16000000)throw new InvalidDataException("分辨率无效或超过 1600 万像素。");
            if(Camera!=null&&(width!=Camera.width||height!=Camera.height))throw new InvalidDataException("图像分辨率在任务中发生变化。");
            img=new FormatConvertedBitmap(src,PixelFormats.Bgr24,null,0);
            int stride=3*width;
            var bgr=new byte[stride*height];
            img.CopyPixels(bgr,stride,0);
            var cam=Camera??new Camera{width=width,height=height,cx=options.Cx??width/2.0,cy=options.Cy??height/2.0};
            double maxR=Math.Min(Math.Min(cam.cx,width-1-cam.cx),Math.Min(cam.cy,height-1-cam.cy))-1;
            double nominal=options.Scale*options.Diameter/2+options.Offset;
            double lo=Math.Max(2,nominal-options.Band),hi=Math.Min(maxR,nominal+options.Band);
            if(nominal<lo+3||nominal>hi-3)throw new InvalidDataException($"预期环半径 {nominal:F1} px 超出有效区域。检查内径、中心与标定系数。");
            int n=(int)((hi-lo)*2)+1;
            double Sample(int pos)=>.68*bgr[pos+2]+.22*bgr[pos+1]+.1*bgr[pos];
            var y=new double[n];var rho=new double[N];var valid=new bool[N];
            for(int i=0;i<N;i++){
                double x=cam.cx+lo*design[i,1],h=cam.cy+lo*design[i,2],avg=0;
                for(int j=0;j<n;j++,x+=.5*design[i,1],h+=.5*design[i,2]){
                    int u=(int)x,b=(int)h,pos=b*stride+3*u;
                    double dx=x-u,dy=h-b;
                    y[j]=((1-dx)*Sample(pos)+dx*Sample(pos+3))*(1-dy)+
                        ((1-dx)*Sample(pos+stride)+dx*Sample(pos+stride+3))*dy;
                    avg+=y[j];
                }
                double Val(int k)=>(y[k-1]+y[k]+y[k+1])/3;
                int p=1;double top=Val(1);
                for(int j=2;j<n-1;j++){double a=Val(j);if(a>top){top=a;p=j;}}
                if(p<2||p>n-3||top<20||top-avg/n<12)continue;
                double left=Val(p-1),right=Val(p+1),den=left+right-2*top;
                double shift=Math.Abs(den)<1e-8?0:.25*(left-right)/den;
                rho[i]=lo+.5*p+shift;valid[i]=true;
            }
            int good=valid.Count(x0=>x0);
            if(good<N*.8)throw new InvalidDataException($"有效环线仅 {100.0*good/N:F0}%（要求至少 80%）。");
            int first=Array.FindIndex(valid,k=>k),prev=first;
            for(int i=first+1;i<=first+N;i++)if(valid[i%N]){
                if(i-prev>41)throw new InvalidDataException("连续缺失环线超过 20°。");
                for(int j=prev+1;j<i;j++)rho[j%N]=rho[prev%N]+(rho[i%N]-rho[prev%N])*(j-prev)/(i-prev);
                prev=i;
            }
            rho=Smooth(rho);
            var r=rho.Select(a=>(a-options.Offset)/options.Scale).ToArray();
            if(r.Min()<=0)throw new InvalidDataException("反演半径非正，请检查标定。");
            var delta=Residual(r,valid);var detected=Detect(delta,valid,z,out double threshold);
            Camera=cam;
            return new Frame{origin=file,t_s=t,z_est_mm=z,imu=imu??new Sensors(),hasImu=imu!=null,coverage=good/(double)N,
                threshold=threshold,odom=new Sensors{vx_mps=v/1000,distance_m=z/1000},Jpeg=bytes,peak_mm=delta.Where((a,i)=>valid[i]).Max(a=>Math.Abs(a)),
                R=r.Select(a=>(float)a).ToArray(),Rho=rho.Select(a=>(float)a).ToArray(),D=delta.Select(a=>(float)a).ToArray(),
                Truth=new float[N],detections=detected};
        }
    }
}
}
