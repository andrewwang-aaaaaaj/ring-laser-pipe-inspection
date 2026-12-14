using System;
using System.IO;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Media;
using static Scaner.Theme;

namespace Scaner {
internal partial class Main {
    void Welcome(FrameworkElement identity){
        SizeGrid(root,"64 * 44","*");
        Put(root,Divide(Bar(identity,Btn("使用帮助",Help)),bottom:true));
        var center=new StackPanel{HorizontalAlignment=HorizontalAlignment.Center,VerticalAlignment=VerticalAlignment.Center,
            Margin=new Thickness(0,0,0,35)};
        center.Children.Add(new ScopeIcon{Height=144,Width=234});
        void Caption(string s,double size,string color,double spacing,bool bold=false){
            var line=T(s,size,color,bold);
            line.HorizontalAlignment=HorizontalAlignment.Center;line.Margin=new Thickness(0,spacing,0,0);
            center.Children.Add(line);
        }
        Caption("开始管道检测",28,Ink,12,true);
        Caption("新建检测以导入图像或接收实时数据，也可以打开已保存的任务。",14,Muted,12);
        Button StartButton(string label,string icon,Action click,bool primary,string tip){
            var b=Btn("",click,primary);
            var caption=new TextBlock{Text=label,FontSize=15,VerticalAlignment=VerticalAlignment.Center,Margin=new Thickness(10,0,0,0)};
            b.Content=Row(Symbol(icon,17),caption);b.Width=165;b.Height=45;
            b.Margin=new Thickness(7,0,7,0);b.ToolTip=tip;
            return b;
        }
        var actions=Row(StartButton("新建检测","M10,2 V18 M2,10 H18",Acquire,true,"Ctrl + N"),
            StartButton("打开任务","M2,16 V4 H8 L10,6 H18 V9 M2,16 L5,9 H20 L17,16 Z",Open,false,"Ctrl + O"));
        actions.Margin=new Thickness(0,30,0,0);actions.HorizontalAlignment=HorizontalAlignment.Center;
        center.Children.Add(actions);
        Caption("支持拖入图像文件夹或 .rscan 任务文件",12,Muted,20);
        Put(root,center,1);
        Put(root,Divide(Bar(T("   等待输入",12,Muted),T("3D scaner    /    2.2.1    ",12,Muted)),top:true),2);
        AllowDrop=true;
        static string Source(IDataObject data){
            var files=data.GetData(DataFormats.FileDrop) as string[];
            if(files==null||files.Length!=1)return null;
            string f=files[0];
            return Directory.Exists(f)||Path.GetExtension(f).Equals(".rscan",StringComparison.OrdinalIgnoreCase)?f:null;
        }
        DragOver+=(_,e)=>{e.Effects=Source(e.Data)!=null?DragDropEffects.Copy:DragDropEffects.None;e.Handled=true;};
        Drop+=(_,e)=>{
            string f=Source(e.Data);e.Handled=true;
            if(f!=null)Dispatcher.BeginInvoke(new Action(()=>{if(Directory.Exists(f))AcquireFrom(f);else OpenTask(f);}));
        };
    }
    // Decorative pipe outline, independent of camera images and inspection data.
    sealed class ScopeIcon:FrameworkElement {
        protected override void OnRender(DrawingContext dc){
            var pale=B("#B6CCEE");var blue=B(Accent);
            var ring=new Pen(pale,1.5);
            for(int i=0;i<6;i++){
                double x=78+i*16,y=79-i*3;
                dc.DrawEllipse(null,ring,new Point(x,y),30,46);
            }
            dc.DrawLine(ring,new Point(78,33),new Point(158,18));
            dc.DrawLine(ring,new Point(78,125),new Point(158,110));
            dc.DrawEllipse(B("#F1F6FF"),new Pen(blue,2.6),new Point(78,79),30,46);
            dc.DrawEllipse(null,new Pen(B("#799FE9"),1.5),new Point(78,79),23,37);
            var focus=new Pen(blue,2);
            foreach(int sign in new[]{-1,1})foreach(int v in new[]{-1,1}){
                var corner=new Point(117+sign*95,72+v*64);
                dc.DrawLine(focus,corner,new Point(corner.X-sign*17,corner.Y));
                dc.DrawLine(focus,corner,new Point(corner.X,corner.Y-v*17));
            }
        }
    }
}
}
