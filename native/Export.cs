using System;
using System.IO;
using System.Linq;
using System.Collections.Generic;
using System.Windows;
using System.Windows.Media;
using System.Windows.Media.Imaging;
using Microsoft.Win32;
using System.Text;
using System.Globalization;
using static Scaner.Theme;

namespace Scaner {
internal partial class Main {
    void SaveCsv()=>Save(page==2?"缺陷台账":page==3?(Data.Job?"逐帧记录":"工况评测"):$"剖面_{Index+1:000}","csv",p=>Csv(p,page));
    void SavePdf()=>Save($"管道检测报告_{Index+1:000}","pdf",Report);
    void Save(string name,string ext,Action<string> write){
        Pause();
        var dialog=new SaveFileDialog{FileName=name,DefaultExt="."+ext,Filter=$"{ext.ToUpper()} 文件|*.{ext}"};
        if(dialog.ShowDialog(this)!=true)return;
        try{write(dialog.FileName);info.Text="已导出   "+Path.GetFileName(dialog.FileName)+"  ";}
        catch(Exception ex){MessageBox.Show(this,ex.Message,"导出失败");}
    }
    static string Val(object v){
        string s=Convert.ToString(v,CultureInfo.InvariantCulture);
        if(v is string&&s.Length>0&&"=+-@\r\t".Contains(s[0]))s="'"+s;
        return s.IndexOfAny(new[]{',','"','\n','\r'})<0?s:"\""+s.Replace("\"","\"\"")+"\"";
    }
    void Csv(string path,int tab){
        using(var w=new StreamWriter(path,false,new UTF8Encoding(true))){
            void Row(params object[] a)=>w.WriteLine(string.Join(",",a.Select(Val)));
            if(Data.Job&&tab==3){
                Row("image","t_s","z_est_mm","peak_mm","threshold_mm","candidates","coverage","has_imu","ax","ay","az","gx","gy","gz","position_source");
                foreach(var f in Data.frames)Row(f.origin,f.t_s,f.z_est_mm,f.peak_mm,f.threshold,f.Candidates,f.coverage,f.hasImu,f.Ax,f.Ay,f.Az,
                    f.hasImu?(double?)f.imu.gx:null,f.hasImu?(double?)f.imu.gy:null,f.hasImu?(double?)f.imu.gz:null,Data.positionSource);
            }else if(Data.Job&&tab==2){
                Row("id","kind","z_est_mm","theta_deg","delta_mm","frames","score","status","frame_1based","image");
                foreach(var r in Data.Ledger)Row(r.No,r.Det.kind,r.Z,r.Angle,r.Amp,r.Count,r.Score,r.Status,r.FrameNo,Data.frames[r.FrameNo-1].origin);
            }else if(tab==2){
                Row("gt_id","det_id","kind_gt","kind_detected","z_gt_mm","z_est_mm","theta_gt_deg","theta_est_deg","amp_gt_mm","amp_est_mm","angle_error_deg","amp_error_mm","frames","score","status","frame_1based");
                foreach(var r in Data.Ledger)Row(r.GT==null?"":r.No,r.Det?.id,r.GT?.kind,r.Det?.kind,r.TrueZ,r.Z,r.TrueAngle,r.Angle,r.TrueAmp,r.Amp,r.AngleErr,r.AmpErr,r.Count,r.Score,r.Status,r.FrameNo);
            }else if(tab==3){
                Row("trial","defect","radius_mm","ovality_mm","theta_true","z_true","amp_true","detected","located","kind_detected","theta_det","amp_det","n_det","error","theta_err","amp_err");
                foreach(var r in Data.trials)Row(r.trial,r.defect,r.radius_mm,r.ovality_mm,r.theta_true,r.z_true,r.amp_true,r.detected,r.located,r.kind_detected,r.theta_det,r.amp_det,r.n_det,r.error,r.theta_err,r.amp_err);
            }else{
                Row("frame_1based","t_s","z_est_mm","theta_deg","rho_px","r_measured_mm","baseline_mm","delta_mm","delta_truth_mm");
                for(int k=0;k<Data.rays;k++)Row(Index+1,F.t_s,F.z_est_mm,360.0*k/Data.rays,F.Rho[k],F.R[k],F.R[k]-F.D[k],F.D[k],Data.Job?(float?)null:F.Truth[k]);
            }
        }
    }
    void Report(string path){
        Theme.PrintPalette=true;
        try{WriteReport(path);}finally{Theme.PrintPalette=false;}
    }
    void WriteReport(string path){
        var images=new List<byte[]>();
        int count=1+Math.Max(1,(Data.Ledger.Count+20)/21);
        for(int i=0;i<count;i++){
            var visual=new DrawingVisual();
            using(var d=visual.RenderOpen()){
                d.DrawRectangle(Brushes.White,null,new Rect(0,0,840,1188));
                d.DrawRectangle(B(Panel),null,new Rect(0,0,840,113));
                Text(d,"3D scaner    /    环形激光管道检测",44,25,25,Ink,0,true);
                Text(d,Data.Job?Data.name+"    /    "+Data.positionSource+"    /    候选待复核":"离线仿真验证     ·     "+Data.name,45,71,14,Muted);
                Text(d,DateTime.Now.ToString("yyyy-MM-dd  HH:mm"),795,37,14,Ink,1);
                if(i==0)Summary(d);else TablePage(d,(i-1)*21);
                Rule(d,44,1080,796,1080,"#BCC9D6");
                Text(d,Data.Job?"结果基于输入标定和轴向位置。候选需人工复核，不能直接推断壁厚。":"仅供仿真方法验证。实机精度与剩余壁厚需另行测量。",44,1096,13,Panel);
                Text(d,$"{i+1}   /   {count}",796,1096,13,Panel,1);
                Text(d,(Data.Job?"有效图像串联    SHA-256    ":"ui_data.json    SHA-256    ")+Data.fingerprint,44,1130,11,"#4B637C");
            }
            var bitmap=new RenderTargetBitmap(1680,2376,192,192,PixelFormats.Pbgra32);bitmap.Render(visual);
            var jpg=new JpegBitmapEncoder{QualityLevel=94};jpg.Frames.Add(BitmapFrame.Create(bitmap));
            using(var ms=new MemoryStream()){jpg.Save(ms);images.Add(ms.ToArray());}
        }
        Pdf.Write(path,images);
    }
    void Summary(DrawingContext d){
        var f=F;var stats=Data.metrics;
        void Title(string s,double y)=>Text(d,s,44,y,19,Panel,0,true);
        Title($"01    第 {Index+1} 帧    /    z = {f.z_est_mm:F1} mm    /    t = {f.t_s:F1} s",139);
        double scaleImage=Math.Min(420.0/Data.meta.camera.width,236.25/Data.meta.camera.height);
        d.DrawImage(Data.Image(Index),new Rect(44,185,Data.meta.camera.width*scaleImage,Data.meta.camera.height*scaleImage));
        string[] info={$"管道内径     {Data.meta.pipe.radius_mm*2:F1} mm",$"总帧数         {Last+1} 帧",$"重建点数     {stats.point_count:N0}",
            $"Δr MAE       {stats.delta_mae_mm:F6} mm",$"Δr RMSE     {stats.delta_rmse_mm:F6} mm",$"缺陷匹配     {Data.Ledger.Count(r=>r.Status=="匹配")} / {Data.meta.gt_defects.Length}"};
        if(Data.Job){
            info[3]=$"有效环线    {f.coverage:P1}";info[4]=$"IMU 同步    {stats.sensor_counts.imu} 帧";info[5]=$"合并候选    {Data.defects.Length} 处";
        }
        for(int j=0;j<info.Length;j++)Text(d,info[j],500,190+37*j,15,Panel);
        Title("02    当前截面径向偏差    /    mm",460);
        var rect=new Rect(44,503,752,175);
        d.DrawRectangle(B(Panel),null,rect);
        double scale=70/Math.Max(.6,f.peak_mm);
        Rule(d,54,590,785,590,Muted);
        double limit=Data.Job?f.threshold:.34;
        foreach(double sign in new[]{-1.0,1.0})Rule(d,54,590+sign*limit*scale,785,590+sign*limit*scale,Gold,1,true);
        PathLine(d,Data.rays,j=>new Point(54+731.0*j/Data.rays,590-scale*f.D[j]),Mint,1.8);
        Text(d,$"0° — 360°     ·     峰值 {f.peak_mm:F4} mm     ·     橙色虚线为  ± {limit:F3} mm     ·     本帧候选 {f.detections.Length} 个",44,689,13,Panel);
        Title("03    管壁展开图    /    C 扫描",749);
        d.DrawImage(Data.Map,new Rect(44,798,752,194));
        double x=44+752.0*(Last==0?.5:Data.Job?(F.z_est_mm-Data.frames[0].z_est_mm)/(Data.frames[Last].z_est_mm-Data.frames[0].z_est_mm):(double)Index/Last);
        Rule(d,x,798,x,992,Gold,2,true);
        Text(d,$"轴向 {Data.frames[0].z_est_mm:F0} — {Data.frames[Last].z_est_mm:F0} mm     ·     环向自下而上 0° — 360°     ·     虚线为当前帧",44,1006,13,Panel);
    }
    void TablePage(DrawingContext d,int first){
        Text(d,"04    缺陷台账   /   位置与幅值",44,142,20,Panel,0,true);
        Text(d,Data.Job?$"有效 {Data.frames.Length} 帧，跳过 {Data.rejected} 帧。列出合并后的峰值位置，距离单位 mm。":"检测结果按轴向差 ≤ 120 mm、环向角差 ≤ 12° 与真值匹配。长度单位为 mm。",44,184,14,Panel);
        double[] x={52,139,224,320,410,503,592,692};
        void LineOf(string[] cells,int i){
            double y=226+i*32;
            d.DrawRectangle(B(i==0?Panel:i%2==0?"#EDF2F7":"#FAFBFC"),null,new Rect(44,y,752,32));
            for(int j=0;j<cells.Length;j++)Text(d,cells[j],x[j],y+6,13,i==0?Ink:Panel,0,i==0);
        }
        if(Data.Job){
            LineOf(new[]{"编号","类型","轴向位置","角度 °","检测幅值","帧数","峰值帧","状态"},0);int n=1;
            foreach(var r in Data.Ledger.Skip(first).Take(21))
                LineOf(new[]{r.No,r.Found,$"{r.Z:F2}",$"{r.Angle:F2}",$"{r.Amp:F3}",r.Count.ToString(),r.FrameNo.ToString(),r.Status},n++);
            var cone=Data.meta.cone;var cam=Data.meta.camera;
            Text(d,$"线性标定    a = {cone.rho_per_mm:G5} px/mm    b = {cone.rho_offset_px:G5} px    中心 ({cam.cx:F1}, {cam.cy:F1})",44,958,15,Panel);
            Text(d,"正偏差表示半径增加，负偏差表示半径减小。类型沿用仿真名称，实物方向需核对。",44,996,14,Panel);
            Text(d,"IMU 仅按时间同步。轴向位置取决于输入里程、给定速度或帧间距。",44,1027,13,Panel);
            return;
        }
        LineOf(new[]{"编号","类型","轴向位置","角度 °","检测幅值","幅值差","定位帧","状态"},0);
        int row=1;
        foreach(var r in Data.Ledger.Skip(first).Take(21))
            LineOf(new[]{r.No,r.Found,$"{r.Z:F2}",$"{r.Angle:F2}",$"{r.Amp:F3}",$"{r.AmpErr:F3}",r.FrameNo.ToString(),r.Status},row++);
        var pass=Data.trials.Where(t=>t.detected==1).ToArray();
        Text(d,$"随机工况     /     联合匹配 {pass.Length} / {Data.trials.Length}",44,958,17,Panel,0,true);
        if(pass.Length>0)Text(d,$"匹配样本的幅值 MAE 为 {pass.Average(t=>t.amp_err):F4} mm，角度 MAE 为 {pass.Average(t=>t.theta_err):F4}°。",44,996,14,Panel);
        Text(d,"随机工况仅在预设缺陷位置取帧，角差不超过 12° 且类型正确才计为匹配。",44,1027,13,Panel);
    }
}
// A PDF page contains one native WPF print surface at 192 dpi. No browser or print driver.
static class Pdf {
    public static void Write(string path,List<byte[]> pages){
        using(var file=File.Create(path)){
            var positions=new List<long>();
            void S(string s){var bytes=Encoding.ASCII.GetBytes(s);file.Write(bytes,0,bytes.Length);}
            void Obj(int id,string body){positions.Add(file.Position);S($"{id} 0 obj\n{body}\n");}
            S("%PDF-1.4\n");
            Obj(1,"<< /Type /Catalog /Pages 2 0 R >>\nendobj");
            Obj(2,$"<< /Type /Pages /Count {pages.Count} /Kids [ "+string.Join(" ",pages.Select((p,i)=>(3+i*3)+" 0 R"))+" ] >>\nendobj");
            for(int i=0;i<pages.Count;i++){
                int id=3+3*i;var jpg=pages[i];
                Obj(id,$"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Resources << /XObject << /Im {id+1} 0 R >> >> /Contents {id+2} 0 R >>\nendobj");
                Obj(id+1,$"<< /Type /XObject /Subtype /Image /Width 1680 /Height 2376 /ColorSpace /DeviceRGB /BitsPerComponent 8 /Filter /DCTDecode /Length {jpg.Length} >>\nstream");
                file.Write(jpg,0,jpg.Length);S("\nendstream\nendobj\n");
                string ops="q 595 0 0 842 0 0 cm /Im Do Q\n";
                Obj(id+2,$"<< /Length {ops.Length} >>\nstream\n"+ops+"endstream\nendobj");
            }
            var xref=file.Position;
            S($"xref\n0 {positions.Count+1}\n0000000000 65535 f \n");
            foreach(long position in positions)S(position.ToString("D10")+" 00000 n \n");
            S($"trailer\n<< /Size {positions.Count+1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n");
        }
    }
}
}
