using System;
using System.Windows;
using System.Windows.Media;
using System.Windows.Media.Imaging;
using System.Windows.Input;
using System.Linq;
using System.Globalization;
using System.Collections.Generic;
using static Scaner.Theme;

namespace Scaner {
internal static partial class Theme {
    public const string Bg="#0C131D",Panel="#141F2C",Line="#2A394A",Ink="#E9F1FA",Muted="#9EB2C9",
        Gold="#FFB64B",Mint="#5FE0C3",Blue="#76AEFF",Red="#FF7B70",Dim="#1D2C3E";
    static readonly Dictionary<string,SolidColorBrush> paints=new Dictionary<string,SolidColorBrush>();
    public static SolidColorBrush B(string c){
        c=Paint(c);
        if(!paints.TryGetValue(c,out var b)){
            b=new SolidColorBrush((Color)ColorConverter.ConvertFromString(c));b.Freeze();paints[c]=b;
        }
        return b;
    }
    public static string ColorOf(Feature d)=>d.kind=="dent"?Blue:d.kind=="step"?Ink:Gold;
    public static double Clamp(double x,double lo=0,double hi=1)=>Math.Max(lo,Math.Min(hi,x));
    public static void Text(DrawingContext dc,string text,double x,double y,double size=12,string color=Muted,
                            double align=0,bool bold=false){
        var face=new Typeface(new FontFamily("Segoe UI, Microsoft YaHei UI"),FontStyles.Normal,
                              bold?FontWeights.SemiBold:FontWeights.Normal,FontStretches.Normal);
        var f=new FormattedText(text,CultureInfo.InvariantCulture,FlowDirection.LeftToRight,face,size,B(color),1.0);
        dc.DrawText(f,new Point(x-f.Width*align,y));
    }
    public static void Rule(DrawingContext d,double x,double y,double x2,double y2,string c=Line,double width=1,bool dotted=false){
        var pen=new Pen(B(c),width);
        if(dotted)pen.DashStyle=DashStyles.Dash;
        d.DrawLine(pen,new Point(x,y),new Point(x2,y2));
    }
    public static void PathLine(DrawingContext d,int n,Func<int,Point> xy,string c,double width=1.4,bool dotted=false){
        if(n<2)return;
        var geo=new StreamGeometry();
        using(var ctx=geo.Open()){
            ctx.BeginFigure(xy(0),false,false);
            for(int i=1;i<n;i++)ctx.LineTo(xy(i),true,false);
        }
        geo.Freeze();
        var pen=new Pen(B(c),width);
        if(dotted)pen.DashStyle=DashStyles.Dash;
        d.DrawGeometry(null,pen,geo);
    }
}
internal class Plots:FrameworkElement {
    readonly Main win;
    readonly string type;
    double yaw=.43,roll=-.3,zoom=1;
    Point? start,hover;
    Rect area;
    public Plots(Main w,string kind){
        win=w;type=kind;ClipToBounds=true;
        if(type=="cloud")Cursor=Cursors.SizeAll;
        if(type=="map"||type=="trend")Cursor=Cursors.Hand;
        MouseLeftButtonDown+=(_,e)=>{
            var p=e.GetPosition(this);
            if(type=="cloud"){
                if(e.ClickCount==2){Reset();return;}
                start=p;CaptureMouse();
            }
            if((type=="map"||type=="trend")&&area.Contains(p))win.Seek(At(p.X));
        };
        MouseMove+=(_,e)=>{
            Point p=e.GetPosition(this);
            if(start.HasValue){
                yaw=Clamp(yaw+(p.X-start.Value.X)*.009,-1.5,1.5);
                roll+=(p.Y-start.Value.Y)*.015;start=p;InvalidateVisual();
            }
            if(type=="bench"||type=="map"||type=="profile"||type=="delta"||type=="trend"||type=="zoom"){
                hover=p;InvalidateVisual();
            }
        };
        MouseLeave+=(_,e)=>{hover=null;InvalidateVisual();};
        MouseLeftButtonUp+=(_,e)=>{start=null;ReleaseMouseCapture();};
        LostMouseCapture+=(_,e)=>start=null;
        MouseWheel+=(_,e)=>{if(type=="cloud"){zoom=Clamp(zoom*(e.Delta>0?1.12:.89),.5,4);InvalidateVisual();e.Handled=true;}};
    }
    public bool IsCloud=>type=="cloud";
    public (double,double,double) View {
        get=>(yaw,roll,zoom);
        set{(yaw,roll,zoom)=value;InvalidateVisual();}
    }
    public void Reset(){yaw=.43;roll=-.3;zoom=1;InvalidateVisual();}
    Scan A=>win.Data;
    Frame F=>A.frames[win.Index];
    int N=>A.frames.Length;
    int At(double x){
        double u=Clamp((x-area.Left)/area.Width);
        if(!A.Job)return (int)Math.Round(u*(N-1));
        return A.Nearest(A.frames[0].z_est_mm+u*(A.frames[N-1].z_est_mm-A.frames[0].z_est_mm));
    }
    double X(int k){
        if(N==1)return area.Left+area.Width*.5;
        double z0=A.frames[0].z_est_mm;
        return area.Left+area.Width*(A.Job?(A.frames[k].z_est_mm-z0)/(A.frames[N-1].z_est_mm-z0):(double)k/(N-1));
    }
    public static BitmapSource Heat(Scan a){
        int n=a.frames.Length,m=a.rays;
        var pixels=new int[n*m];
        int k=0;
        for(int i=0;i<n;i++){
            double target=a.frames[0].z_est_mm+(a.frames[n-1].z_est_mm-a.frames[0].z_est_mm)*i/Math.Max(1,n-1);
            while(k+1<n&&Math.Abs(target-a.frames[k+1].z_est_mm)<Math.Abs(target-a.frames[k].z_est_mm))k++;
            for(int j=0;j<m;j++)pixels[(m-1-j)*n+i]=Tint(a.frames[a.Job?k:i].D[j],1,false);
        }
        var image=BitmapSource.Create(n,m,96,96,PixelFormats.Bgr32,null,pixels,n*4);image.Freeze();return image;
    }
    static int Tint(double d,double brightness,bool cloud){
        double v=Clamp(Math.Abs(d)/(cloud?1.15:.76));
        double r=cloud?127:32,g=cloud?168:49,b=cloud?200:68;
        int red=(int)((r+((d<0?60:255)-r)*v)*brightness);
        int green=(int)((g+((d<0?151:168)-g)*v)*brightness);
        int blue=(int)((b+((d<0?255:46)-b)*v)*brightness);
        return red<<16|green<<8|blue;
    }
    protected override void OnRender(DrawingContext d){
        double w=ActualWidth,h=ActualHeight;
        if(w<70||h<44)return;
        d.DrawRectangle(Brushes.Transparent,null,new Rect(0,0,w,h));
        if(type=="camera")Camera(d,w,h);
        else if(type=="cloud")Cloud(d,w,h);
        else if(type=="map")Map(d,w,h);
        else if(type=="speed")Speed(d,w,h);
        else if(type=="bench")Benchmark(d,w,h);
        else Chart(d,w,h);
    }
    void Camera(DrawingContext d,double w,double h){
        var cam=A.meta.camera;
        double sc=Math.Min(w/cam.width,h/cam.height);
        double left=(w-sc*cam.width)/2,top=(h-sc*cam.height)/2;
        var rect=new Rect(left,top,sc*cam.width,sc*cam.height);
        d.DrawRectangle(B("#090F16"),null,new Rect(0,0,w,h));
        d.DrawImage(A.Image(win.Index),rect);
        Point Pixel(double angle){
            var k=(int)Math.Round(angle*A.rays/360)%A.rays;
            var r=F.Rho[k];double t=angle*Math.PI/180;
            return new Point(left+(cam.cx+r*Math.Cos(t))*sc,top+(cam.cy+r*Math.Sin(t))*sc);
        }
        PathLine(d,A.rays+1,i=>Pixel(360.0*i/A.rays),"#5BE6D6",1.2);
        foreach(var f in F.detections)
            d.DrawEllipse(B(ColorOf(f)),new Pen(Brushes.White,1.1),Pixel(f.theta_deg),4.5,4.5);
        if(win.Truth)foreach(var g in A.meta.gt_defects.Where(t=>Math.Abs(t.z_mm-F.z_true_mm)<=15))
            d.DrawEllipse(null,new Pen(Brushes.White,1.4),Pixel(g.theta_deg),9,9);
        Text(d,"CAM 01",12,8,11,"#F7FAFF");
        Text(d,$"{cam.width} × {cam.height}",w-12,h-23,11,"#DDE9F6",1);
    }
    void Map(DrawingContext d,double w,double h){
        area=new Rect(40,9,w-67,h-38);
        d.DrawImage(A.Map,area);
        for(int i=0;i<=4;i++){
            double y=area.Bottom-area.Height*i/4;
            Text(d,(90*i)+"°",area.X-7,y-8,11,Muted,1);
            Rule(d,area.Left,y,area.Right,y,"#405367",.6);
        }
        AxisZ(d);
        if(win.Truth)foreach(var f in A.meta.gt_defects)
            d.DrawEllipse(null,new Pen(Brushes.White,1.2),new Point(X(A.Nearest(f.z_mm)),area.Bottom-f.theta_deg/360*area.Height),8,8);
        foreach(var f in A.defects){
            var p=new Point(X(A.Nearest(f.z_mm)),area.Bottom-f.theta_deg/360*area.Height);
            d.DrawEllipse(B(ColorOf(f)),new Pen(B(Bg),1),p,4.8,4.8);
        }
        Rule(d,X(win.Index),area.Top,X(win.Index),area.Bottom,"#FFC167",1.8,true);
        if(hover.HasValue&&area.Contains(hover.Value)){
            int i=At(hover.Value.X),j=(int)Math.Round((area.Bottom-hover.Value.Y)/area.Height*A.rays)%A.rays;
            Hint(d,$"{A.frames[i].z_est_mm:F0} mm    {360.0*j/A.rays:F1}°    {A.frames[i].D[j]:+0.000;-0.000;0} mm");
        }
    }
    void AxisZ(DrawingContext d){
        int step=Math.Min(Math.Max(N-1,1),ActualWidth>600?6:3);if(N==1){Text(d,A.frames[0].z_est_mm.ToString("F1"),X(0),area.Bottom+5,11,Muted,.5);return;}
        for(int i=0;i<=step;i++){
            int k=(int)Math.Round((N-1)*i/(double)step);
            double value=A.Job?A.frames[0].z_est_mm+(A.frames[N-1].z_est_mm-A.frames[0].z_est_mm)*i/step:A.frames[k].z_est_mm;
            Text(d,value.ToString("0.#"),A.Job?area.Left+area.Width*i/step:X(k),area.Bottom+5,11,Muted,.5);
        }
    }
    void Hint(DrawingContext d,string title){
        double width=Math.Min(236,area.Width),left=Clamp(hover.Value.X-width/2,area.X,area.Right-width);
        double y=hover.Value.Y>area.Top+38?hover.Value.Y-34:hover.Value.Y+7;
        d.DrawRoundedRectangle(B("#EE091420"),new Pen(B(Line),1),new Rect(left,y,width,27),4,4);
        Text(d,title,left+width/2,y+5,11.5,"#FFFFFF",.5);
    }
    void Chart(DrawingContext d,double w,double h){
        bool trend=type=="trend",profile=type=="profile",local=type=="zoom";
        int m=A.rays;
        float peak=F.D.Max(t=>Math.Abs(t));
        int center=Array.FindIndex(F.D,a=>Math.Abs(a)==peak);
        int n=trend?N:local?m/4+1:m+1;
        int Id(int k)=>(k+(local?center-m/8:0)+m)%m;
        double Value(int k)=>trend?A.frames[k].peak_mm:profile?F.R[Id(k)]:F.D[Id(k)];
        double basis=profile?A.meta.pipe.radius_mm:0;
        double max=Enumerable.Range(0,n).Max(x=>Math.Abs(Value(x)-basis));
        max=Math.Max(.6,Math.Ceiling(max*6)/5);
        double lo=trend?0:basis-max,hi=basis+max;
        area=new Rect(48,11,w-68,h-39);
        double Y(double value)=>area.Bottom-area.Height*(value-lo)/(hi-lo);
        double Pos(int k)=>trend?X(k):area.X+area.Width*(n==1?.5:(double)k/(n-1));
        int lines=h>148?4:2;
        for(int j=0;j<=lines;j++){
            double y=lo+(hi-lo)*j/lines;
            Text(d,y.ToString("0.0"),area.X-8,Y(y)-8,11,Muted,1);
            Rule(d,area.X,Y(y),area.Right,Y(y),Line);
        }
        if(trend)AxisZ(d);
        else for(int j=0;j<=4;j++){
            double x=area.Left+area.Width*j/4;
            Rule(d,x,area.Top,x,area.Bottom,Line,.7);
            Text(d,(local?(-45+22.5*j).ToString("0.#"):(90*j).ToString())+"°",x,area.Bottom+5,11,Muted,.5);
        }
        if(!profile){
            double limit=A.Job&&!trend?F.threshold:.34;
            if(limit<=hi)Rule(d,area.Left,Y(limit),area.Right,Y(limit),"#AD824B",1,true);
            if(!trend&&limit<=hi)Rule(d,area.Left,Y(-limit),area.Right,Y(-limit),"#527DAD",1,true);
        }else PathLine(d,n,j=>new Point(Pos(j),Y(F.R[Id(j)]-F.D[Id(j)])),Muted,1.5,true);
        PathLine(d,n,j=>new Point(Pos(j),Y(Value(j))),Mint,1.7);
        if(!trend&&win.Truth)
            PathLine(d,n,j=>new Point(Pos(j),Y((profile?F.R[Id(j)]-F.D[Id(j)]:0)+F.Truth[Id(j)])),Gold,1.1,true);
        if(trend){
            Rule(d,X(win.Index),area.Y,X(win.Index),area.Bottom,Gold,1.4,true);
            foreach(var k in A.Stops)d.DrawEllipse(B(Gold),null,new Point(Pos(k),Y(Value(k))),3,3);
        }else if(!local){
            foreach(var f in F.detections){
                int j=(int)Math.Round(f.theta_deg*m/360)%m;
                d.DrawEllipse(B(ColorOf(f)),new Pen(B(Ink),1),new Point(Pos(j),Y(Value(j))),4,4);
            }
        }
        if(hover.HasValue&&area.Contains(hover.Value)){
            int j=trend?At(hover.Value.X):(int)Math.Round((hover.Value.X-area.X)/area.Width*(n-1));
            Rule(d,Pos(j),area.Y,Pos(j),area.Bottom,Muted,.8,true);
            string key=trend?$"z  {A.frames[j].z_est_mm:F1} mm":$"θ  {360.0*Id(j)/m:F1}°";
            Hint(d,$"{key}     {Value(j):F4} mm");
        }
    }
    void Benchmark(DrawingContext d,double w,double h){
        if(A.trials.Length==0){Text(d,"无评测数据",5,8);return;}
        var rows=A.trials.Where(t=>t.detected==1&&t.amp_err.HasValue).ToList();
        double split=w*.33;
        var names=new[]{"bump","dent","step"};
        var colors=new[]{Gold,Blue,Mint};
        for(int i=0;i<3;i++){
            var group=A.trials.Where(t=>t.defect==names[i]).ToList();
            int pass=group.Count(t=>t.detected==1);
            double y=(i+.5)*h/3;
            Text(d,Scan.Kind(names[i]),3,y-9,12,colors[i]);
            Rule(d,46,y,split-97,y,Line,7);
            if(group.Count>0)Rule(d,46,y,46+(split-143)*pass/group.Count,y,colors[i],7);
            Text(d,$"{pass} / {group.Count}",split-24,y-9,12,Ink,1);
        }
        if(rows.Count==0)return;
        double lo=Math.Floor(rows.Min(r=>r.Diameter)),hi=Math.Max(lo+1,Math.Ceiling(rows.Max(r=>r.Diameter)));
        double max=Math.Max(.01,Math.Ceiling(rows.Max(r=>r.amp_err.Value)*100)/100);
        area=new Rect(split+76,8,w-split-110,h-33);
        for(int i=0;i<=2;i++){
            double y=area.Bottom-area.Height*i/2;
            Rule(d,area.Left,y,area.Right,y,Line);
            Text(d,$"{max*i/2:F3}",area.Left-8,y-7,10.5,Muted,1);
        }
        Text(d,"误差 mm",split-7,area.Y-4,10,Muted);
        Text(d,$"{lo:F0}",area.Left,area.Bottom+5,11,Muted,.5);
        Text(d,"内径 mm",area.Left+area.Width/2,area.Bottom+5,11,Muted,.5);
        Text(d,$"{hi:F0}",area.Right,area.Bottom+5,11,Muted,.5);
        double distance=12;Trial closest=null;
        foreach(var r in rows){
            var p=new Point(area.Left+area.Width*(r.Diameter-lo)/(hi-lo),area.Bottom-area.Height*r.amp_err.Value/max);
            d.DrawEllipse(B(colors[Math.Max(0,Array.IndexOf(names,r.defect))]),null,p,2.3,2.3);
            if(hover.HasValue&&(p-hover.Value).Length<distance){closest=r;distance=(p-hover.Value).Length;}
        }
        if(closest!=null)Hint(d,$"第 {closest.Group} 组  {closest.Type}    误差 {closest.amp_err:F3} mm");
    }
    void Speed(DrawingContext d,double w,double h){
        if(A.Job){
            var frames=A.frames;
            bool imu=frames.Any(f=>f.hasImu);
            double Xf(int k)=>68+(w-88)*(frames.Length==1?.5:(frames[k].t_s-frames[0].t_s)/Math.Max(1e-9,frames.Last().t_s-frames[0].t_s));
            void DrawJob(double y,double height,bool accel){
                double max=accel?Math.Max(.01,frames.Max(f=>Math.Max(Math.Abs(f.imu.ax),Math.Abs(f.imu.ay)))):Math.Max(.34,frames.Max(f=>f.peak_mm));
                double Yf(double v)=>y+height*(accel?.5-.45*v/max:.95-.9*v/max);
                Text(d,accel?"ax / ay":"|Δr| mm",2,y,11,Muted);
                if(height>38)Text(d,max.ToString("F3"),2,y+18,10,Muted);
                Rule(d,68,Yf(0),w-20,Yf(0),Line);
                void Trace(Func<Frame,double> select,string color){
                    int first=0;
                    while(first<frames.Length){
                        if(accel&&!frames[first].hasImu){first++;continue;}
                        int end=first+1;
                        while(end<frames.Length&&(!accel||frames[end].hasImu))end++;
                        Point P(int i)=>new Point(Xf(first+i),Yf(select(frames[first+i])));
                        if(end==first+1)d.DrawEllipse(B(color),null,P(0),2,2);
                        else PathLine(d,end-first,P,color,1.35);
                        first=end;
                    }
                }
                if(accel){Trace(f=>f.imu.ax,Mint);Trace(f=>f.imu.ay,Blue);}
                else Trace(f=>f.peak_mm,Blue);
                Rule(d,Xf(win.Index),y,Xf(win.Index),y+height,Gold,1.5);
            }
            if(imu)DrawJob(2,h*.44,true);
            DrawJob(imu?h*.52:2,imu?h*.44:h-6,false);return;
        }
        var o=A.odom;var u=A.imu;
        void Draw(double[] ts,double[] one,double[] two,double y,double height,string label,double target){
            double dev=Math.Max(0.0001,Math.Max(one.Max(x=>Math.Abs(x-target)),two.Max(x=>Math.Abs(x-target))))*1.1;
            double W=w-87;
            Text(d,label,1,y,11,Muted);
            if(height>=56)Text(d,(target+dev).ToString("0.000"),1,y+19,10,Muted);
            if(height>=41)Text(d,(target-dev).ToString("0.000"),1,y+height-17,10,Muted);
            double start=ts[0],dur=ts.Last()-start;
            Rule(d,68,y+height*.5,68+W,y+height*.5,Line);
            void Series(double[] arr,string c)=>PathLine(d,ts.Length,i=>new Point(68+W*(ts[i]-start)/dur,
                                                   y+height*.5*(1-(arr[i]-target)/dev)),c,1);
            Series(one,Mint);Series(two,Blue);
            double cx=68+W*(F.t_s-start)/dur;
            Rule(d,cx,y,cx,y+height,Gold,1.5);
        }
        if(h>83)Draw(u.t_s,u.ax,u.ay,3,h*.44,"ax / ay",0);
        Draw(o.t_s,o.left_vel_mps,o.right_vel_mps,h>83?h*.52:2,h>83?h*.44:h-7,"左 / 右轮",o.vx_mps.Average());
    }
    // Orthographic view with a per-pixel depth buffer. Downsampling is display-only.
    void Cloud(DrawingContext d,double w,double h){
        int factor=w*h<=700000?2:1;
        int W=(int)w*factor,H=(int)h*factor;
        var pixels=new int[W*H];
        var depths=new float[W*H];
        int end=win.Index,first=win.Mode==2?end:win.Mode==1?Math.Max(0,end-23):0;
        double radius=A.meta.pipe.radius_mm;
        double span=A.frames[end].z_est_mm-A.frames[first].z_est_mm;
        double length=span==0?0:Clamp(span/radius,1.2,6.6);
        double co=span==0?0:Math.Cos(yaw),si=span==0?-1:Math.Sin(yaw);
        double scale=Math.Min((w-48)/(co*length+2*Math.Abs(si)+.3),(h-42)/2.22)*zoom;
        double rx=Math.Cos(roll),ry=Math.Sin(roll);
        int stride=Math.Max(1,(end-first+1)*A.rays/40000);
        for(int i=first;i<=end;i++){
            Frame f=A.frames[i];
            double z=span==0?0:((f.z_est_mm-A.frames[first].z_est_mm)/span-.5)*length;
            for(int k=0;k<A.rays;k+=stride){
                double a=k*2*Math.PI/A.rays;
                double x=f.R[k]/radius*Math.Cos(a),y=f.R[k]/radius*Math.Sin(a);
                double side=x*rx-y*ry,vertical=x*ry+y*rx;
                int px=(int)(factor*(w*.5+scale*(z*co-side*si))),py=(int)(factor*(h*.49+scale*vertical));
                if(px<2||py<2||px>=W-3||py>=H-3)continue;
                float depth=(float)(10+z*si+side*co);
                int c=Tint(f.D[k],Clamp(.75+.23*side,.42,1),true);
                int size=end-first<34?factor:1;
                for(int dy=1-size;dy<=size;dy++)for(int dx=1-size;dx<=size;dx++){
                    int pos=(py+dy)*W+px+dx;
                    if(depth>depths[pos]){depths[pos]=depth;pixels[pos]=c|unchecked((int)0xff000000);}
                }
            }
        }
        var bitmap=BitmapSource.Create(W,H,96,96,PixelFormats.Bgra32,null,pixels,W*4);
        d.DrawImage(bitmap,new Rect(0,0,w,h));
        foreach(var f in F.detections){
            double a=f.theta_deg*Math.PI/180+roll;
            double r=(radius+f.amplitude_mm)/radius;
            var p=new Point(w*.5+scale*(length*.5*co-r*Math.Cos(a)*si),h*.49+scale*r*Math.Sin(a));
            d.DrawEllipse(B(ColorOf(f)),new Pen(B(Ink),1.5),p,5,5);
            if(p.X<0||p.X>w||p.Y<0||p.Y>h)continue;
            double tx=Clamp(p.X+8,6,w-110),ty=Clamp(p.Y-26,1,h-42);
            d.DrawRectangle(B(Bg),null,new Rect(tx-2,ty,96,16));
            Text(d,f.Label+"  "+f.amplitude_mm.ToString("+0.00;-0.00")+" mm",tx,ty,12,Ink,0,true);
        }
        Text(d,$"{end-first+1} 帧    ·    {(end-first+1)*A.rays:N0} 点",4,h-19,11,Muted);
        Text(d,$"{A.frames[first].z_est_mm:F0} — {F.z_est_mm:F0} mm",w-6,h-19,11,Muted,1);
    }

}
}
