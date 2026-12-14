using System;
using System.IO;
using System.Linq;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Controls.Primitives;
using System.Windows.Input;
using System.Windows.Media;
using System.Windows.Markup;
using static Scaner.Theme;

namespace Scaner {
internal static partial class Theme {
    public const string Accent="#3EDADC",OnAccent="#051F27",Stripe="#192635";
    static readonly string[] keys={Bg,Line,Ink,Muted,Gold,Mint,Blue,Dim,Accent,OnAccent,Stripe};
    static readonly string[] day={"#FBFCFE","#D7E0EE","#142238","#526985","#B4570C","#007E82","#1A54CC","#EAF0F9","#1957CE","#FFFFFF","#F3F6FB"};
    public static bool PrintPalette;
    public static string Paint(string key){
        if(PrintPalette)return key;
        int i=Array.IndexOf(keys,key);
        return i<0?key:day[i];
    }
}

internal partial class Main {
    bool localProfile;
    static readonly string[] paths={
        "M2,7 V3 H7 M13,3 H18 V7 M18,13 V17 H13 M7,17 H2 V13 M7,10 A3,3 0 1 0 13,10 A3,3 0 1 0 7,10",
        "M2,3 V17 H18 M4,11 L7,8 L10,13 L14,6 L18,8",
        "M3,3 H17 V17 H3 Z M3,8 H17 M3,12.5 H17 M8,3 V17",
        "M3,17 V11 H6 V17 Z M9,17 V4 H12 V17 Z M15,17 V8 H18 V17 Z",
        "M2,5 H5 M9,5 H18 M5,3 H9 V7 H5 Z M2,15 H11 M15,15 H18 M11,13 H15 V17 H11 Z"
    };
    static FrameworkElement Symbol(string path,double size=18){
        var shape=new System.Windows.Shapes.Path{Data=Geometry.Parse(path),Stretch=Stretch.Uniform,
            StrokeThickness=1.55,StrokeLineJoin=PenLineJoin.Round,StrokeStartLineCap=PenLineCap.Round,
            StrokeEndLineCap=PenLineCap.Round,Width=size,Height=size,VerticalAlignment=VerticalAlignment.Center};
        shape.SetBinding(System.Windows.Shapes.Shape.StrokeProperty,new System.Windows.Data.Binding("Foreground"){
            RelativeSource=new System.Windows.Data.RelativeSource(System.Windows.Data.RelativeSourceMode.FindAncestor,typeof(Button),1)});
        return shape;
    }
    static FrameworkElement Mark(){
        var canvas=new Canvas{Width=34,Height=34,Margin=new Thickness(4,0,9,0)};
        foreach(int r in new[]{14,9,4}){
            var ring=new System.Windows.Shapes.Ellipse{Width=r*2,Height=r*2,Stroke=B(Accent),StrokeThickness=r==14?2:1.6,
                Opacity=r==9?.62:1,Fill=r==4?B(Accent):null};
            Canvas.SetLeft(ring,17-r);Canvas.SetTop(ring,17-r);canvas.Children.Add(ring);
        }
        return canvas;
    }
    static Border Divide(UIElement view,bool top=false,bool bottom=false,bool left=false,bool right=false){
        return new Border{Child=view,BorderBrush=B(Line),BorderThickness=new Thickness(left?1:0,top?1:0,right?1:0,bottom?1:0)};
    }
    static Grid Pair(FrameworkElement a,FrameworkElement b,string ratio,bool horizontal=true){
        var g=GridOf(horizontal?"*":ratio,horizontal?ratio:"*");
        Put(g,a);Put(g,Divide(b,left:horizontal,top:!horizontal),horizontal?0:1,horizontal?1:0);return g;
    }
    static void NavActive(Button b,bool active){
        b.Foreground=B(active?Accent:Muted);
        b.Background=active?B(Dim):Brushes.Transparent;
        b.BorderBrush=active?B(Accent):Brushes.Transparent;
        b.BorderThickness=new Thickness(3,0,0,0);
        b.FontWeight=active?FontWeights.Bold:FontWeights.Normal;
    }
    void Build(){
        root.Children.Clear();root.RowDefinitions.Clear();root.ColumnDefinitions.Clear();
        plots.Clear();tabs.Clear();modes.Clear();content.Content=null;
        ((Border)Content).Background=Background=root.Background=B(Bg);Foreground=B(Ink);
        Resources=(ResourceDictionary)XamlReader.Parse(Styles.Replace("#1D2C3E",Paint(Dim)).Replace("#E9F1FA",Paint(Ink))
            .Replace("#223347",Paint(Dim)).Replace("#C3D2E4",Paint(Ink)).Replace("#314A61",Paint(Accent)).Replace("#FFCF7D",Paint(OnAccent)));
        root.Margin=new Thickness(12,0,12,0);
        var brand=T("3D scaner",22,Ink,true);brand.FontFamily=new FontFamily("Bahnschrift");
        sub=T(Data==null?"管道内壁检测":Data.Job?Data.name+"  /  "+Data.positionSource:"仿真回放  /  "+Path.GetFileName(currentPath),12,Muted);
        sub.Margin=new Thickness(15,0,0,0);sub.ToolTip=currentPath;
        var identity=new Grid();
        identity.ColumnDefinitions.Add(new ColumnDefinition{Width=GridLength.Auto});
        identity.ColumnDefinitions.Add(new ColumnDefinition());
        Put(identity,Row(Mark(),brand));Put(identity,sub,0,1);
        if(Data==null){Welcome(identity);return;}
        gt=Btn("真值叠加",ToggleTruth);gt.ToolTip="切换真值叠加  G";ToggleTruthState();
        var tool=Row(Btn("＋ 新建检测",Acquire,true),Data.Job?Btn("保存任务",SaveTask):gt,Btn("打开任务",Open),
            Btn("导出 CSV",SaveCsv),Btn("导出 PDF",SavePdf),Btn("关闭任务",EndTask),Btn("帮助",Help));
        var header=Divide(Bar(identity,tool),bottom:true);
        var nav=new StackPanel{VerticalAlignment=VerticalAlignment.Top,Margin=new Thickness(0,10,0,0)};
        for(int i=0;i<names.Length;i++){
            int k=i;
            var tab=Btn("",()=>Select(k));tab.FontSize=13.5;
            var caption=new TextBlock{Text=names[i],Margin=new Thickness(8,0,0,0),VerticalAlignment=VerticalAlignment.Center};
            var row=Row(Symbol(paths[i],16),caption);
            row.Width=118;
            tab.Content=row;tab.ToolTip=$"{i+1}    {names[i]}";
            tab.Padding=new Thickness(6,13,6,13);
            tabs.Add(tab);nav.Children.Add(tab);
        }
        info=T($"内径 {Data.meta.pipe.radius_mm*2:0.#} mm\n{(Data.Job?"行程":"管长")} {Data.meta.pipe.length_mm/1000:0.###} m",12,Muted);
        var stats=Stats();
        pages=new[]{Replay(),Profiles(),LedgerPage(),Data.Job?History():BenchPage(),Algorithm()};
        var controls=Transport();
        SizeGrid(root,"60 78 * 58","150 *");
        Put(root,header,0,0,2);
        var rail=GridOf("* 90");Put(rail,nav);info.Margin=new Thickness(17,0,0,0);info.LineHeight=23;Put(rail,info,1);
        var menu=Divide(rail,right:true);Grid.SetRowSpan(menu,2);Put(root,menu,1);
        Put(root,Divide(stats,bottom:true),1,1);Put(root,content,2,1);Put(root,controls,3,0,2);
        Select(0);Rate();Seek(Index);
    }
    UniformGrid Stats(){
        var stats=new UniformGrid{Rows=1,Columns=7};
        string[] labels={"当前帧","轴向位置","最大 |Δr|","本帧候选","合并缺陷 / 真值","重建点数","仿真 Δr MAE"};
        if(Data.Job){labels[4]="合并候选";labels[6]="环线覆盖率";}
        for(int i=0;i<labels.Length;i++){
            var group=new StackPanel{VerticalAlignment=VerticalAlignment.Center,Margin=new Thickness(12,0,2,0)};
            group.Children.Add(T(labels[i],12,Muted));
            values[i]=Mono("",18.5,i==0?Accent:Ink);
            values[i].Margin=new Thickness(0,2,0,1);group.Children.Add(values[i]);
            notes[i]=T("",11,Muted);group.Children.Add(notes[i]);
            stats.Children.Add(group);
        }
        return stats;
    }
    Grid ReplayLayout(FrameworkElement image,FrameworkElement delta,FrameworkElement cloud,FrameworkElement signals){
        return Pair(Pair(image,delta,".82* 1.18*"),Pair(cloud,signals,"1.08* .92*"),"1* 1.15*",false);
    }
}
}
