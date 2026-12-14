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
    public static readonly string[] Names={"深海监测","白昼分析","琥珀点云","青瓷影像","波形研判"};
    // Background, dividers, text, secondary, amber, curve, negative, controls, accent, inverse, stripe
    static readonly string[] keys={Bg,Line,Ink,Muted,Gold,Mint,Blue,Dim,Accent,OnAccent,Stripe};
    static readonly string[][] palettes={
        new[]{"#0B1522","#25384A","#F1F6FD","#A0B6CC","#FFBB63","#40E2CC","#7BB7FF","#1B2C40","#55E1CD","#062925","#101D2C"},
        new[]{"#FBFCFE","#D7E0EE","#142238","#526985","#B4570C","#007E82","#1A54CC","#EAF0F9","#1957CE","#FFFFFF","#F3F6FB"},
        new[]{"#161718","#3A3B3D","#F5F1E9","#BAB8B2","#FFB54A","#FFDA89","#7FCAFF","#2B2C2E","#FFB64B","#241702","#1F2021"},
        new[]{"#F5F7F1","#CEDAD3","#172F2E","#4C6865","#AD5012","#087668","#1D5FC2","#E0EBE4","#00695B","#FFFFFF","#EDF2EC"},
        new[]{"#131322","#34354A","#F5F5FF","#B1B2D1","#FFB571","#59DED9","#8FB7FF","#292B44","#B4A4FF","#180F38","#1D1E31"}
    };
    public static int Layout {get;private set;}
    public static bool PrintPalette;
    public static bool Light=>Layout==1||Layout==3;
    static string Settings=>System.IO.Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),"3DScaner","layout-22.txt");
    public static void Init(bool testing){
        Layout=1;
        if(testing)return;
        try{
            if(int.TryParse(File.ReadAllText(Settings),out int i)&&i>=0&&i<Names.Length)Layout=i;
        }catch(IOException){}catch(UnauthorizedAccessException){}
    }
    public static void Apply(int i,bool save){
        Layout=i;
        if(!save)return;
        try{
            Directory.CreateDirectory(System.IO.Path.GetDirectoryName(Settings));
            File.WriteAllText(Settings,i.ToString());
        }catch(IOException){}catch(UnauthorizedAccessException){}
    }
    public static string Paint(string key){
        if(PrintPalette)return key;
        int i=Array.IndexOf(keys,key);
        return i<0?key:palettes[Layout][i];
    }
}

internal partial class Main {
    Button appearance;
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
    void Switch(int next,bool save=true){
        if(next==Layout)return;
        int frame=Index,mode=Mode,tab=page,rate=speeds.SelectedIndex,lf=ledgerFilter.SelectedIndex,tf=trialFilter.SelectedIndex;
        var selected=ledger.SelectedItem;
        var sample=bench.SelectedItem;
        bool playing=clock.IsEnabled;
        var camera=plots.First(p=>p.IsCloud).View;
        clock.Stop();
        Apply(next,save);Build();
        plots.First(p=>p.IsCloud).View=camera;
        ledgerFilter.SelectedIndex=lf;trialFilter.SelectedIndex=tf;
        if(selected!=null)ledger.SelectedItem=selected;
        if(sample!=null)bench.SelectedItem=sample;
        speeds.SelectedIndex=rate;SetMode(mode);Select(tab);Seek(frame);
        if(playing)TogglePlay();
    }
    void Pick(){
        var pop=new ContextMenu{PlacementTarget=appearance,Placement=PlacementMode.Bottom,MinWidth=205,FontSize=14};
        for(int i=0;i<Names.Length;i++){
            int next=i;
            var item=new MenuItem{Header=$"0{i+1}    {Names[i]}",IsChecked=i==Layout,Padding=new Thickness(10,6,10,6)};
            item.Click+=(_,e)=>Switch(next);pop.Items.Add(item);
        }
        pop.IsOpen=true;
    }
    static void NavActive(Button b,bool active){
        bool side=Layout==1;
        b.Foreground=B(active?Accent:Muted);
        b.Background=active&&side?B(Dim):Brushes.Transparent;
        b.BorderBrush=active?B(Accent):Brushes.Transparent;
        b.BorderThickness=side?new Thickness(3,0,0,0):new Thickness(0,0,0,2);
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
        sub=T(Data.Job?Data.name+"  /  "+Data.positionSource:currentPath==null?"管道内壁检测   /   仿真示例    2.2":System.IO.Path.GetFileName(currentPath),12,Muted);
        sub.Margin=new Thickness(15,0,0,0);sub.ToolTip=currentPath;
        var identity=new Grid();
        identity.ColumnDefinitions.Add(new ColumnDefinition{Width=GridLength.Auto});
        identity.ColumnDefinitions.Add(new ColumnDefinition());
        Put(identity,Row(Mark(),brand));Put(identity,sub,0,1);
        gt=Btn("真值叠加",ToggleTruth);gt.ToolTip="切换真值叠加  G";ToggleTruthState();
        appearance=Btn($"界面   0{Layout+1}  {Names[Layout]}  ▾",Pick);appearance.ToolTip="选择工作区布局 · F6 循环切换";
        appearance.Foreground=B(Accent);appearance.FontWeight=FontWeights.SemiBold;
        var tool=Row(Btn("＋ 新建检测",Acquire,true),appearance,Data.Job?Btn("保存任务",SaveTask):gt,Btn("打开数据",Open),Btn("导出 CSV",SaveCsv),Btn("导出 PDF",SavePdf),Btn("帮助",Help));
        var header=Divide(Bar(identity,tool),bottom:true);
        bool sideNav=Layout==1,sideStats=Layout==2||Layout==3;
        var nav=new StackPanel{Orientation=sideNav?Orientation.Vertical:Orientation.Horizontal,
            VerticalAlignment=sideNav?VerticalAlignment.Top:VerticalAlignment.Center,Margin=new Thickness(0,sideNav?10:0,0,0)};
        for(int i=0;i<names.Length;i++){
            int k=i;
            var tab=Btn("",()=>Select(k));tab.FontSize=13.5;
            var caption=new TextBlock{Text=names[i],Margin=new Thickness(8,0,0,0),VerticalAlignment=VerticalAlignment.Center};
            var row=Row(Symbol(paths[i],16),caption);
            if(sideNav)row.Width=118;
            tab.Content=row;tab.ToolTip=$"{i+1}    {names[i]}";
            tab.Padding=sideNav?new Thickness(6,13,6,13):new Thickness(13,10,13,10);
            tabs.Add(tab);nav.Children.Add(tab);
        }
        info=T($"内径 {Data.meta.pipe.radius_mm*2:0.#} mm"+(sideNav?"\n":"     /     ")+$"管长 {Data.meta.pipe.length_mm/1000:0.0} m  ",12,Muted);
        if(Data.Job)info.Text=$"内径 {Data.meta.pipe.radius_mm*2:0.#} mm"+(sideNav?"\n":"     /     ")+$"行程 {Data.meta.pipe.length_mm/1000:0.###} m  ";
        var stats=Stats(sideStats);
        pages=new[]{Replay(),Profiles(),LedgerPage(),Data.Job?History():BenchPage(),Algorithm()};
        var controls=Transport();
        if(sideNav){
            SizeGrid(root,"60 78 * 58","150 *");
            Put(root,header,0,0,2);
            var rail=GridOf("* 90");Put(rail,nav);info.Margin=new Thickness(17,0,0,0);info.LineHeight=23;Put(rail,info,1);
            var menu=Divide(rail,right:true);Grid.SetRowSpan(menu,2);Put(root,menu,1);
            Put(root,Divide(stats,bottom:true),1,1);Put(root,content,2,1);Put(root,controls,3,0,2);
        }else{
            var menu=Divide(Bar(nav,info),bottom:true);
            if(sideStats){
                bool left=Layout==2;
                SizeGrid(root,"60 46 * 58",left?"164 *":"* 164");
                Put(root,header,0,0,2);Put(root,menu,1,0,2);
                Put(root,Divide(stats,left:!left,right:left),2,left?0:1);
                Put(root,content,2,left?1:0);Put(root,controls,3,0,2);
            }else{
                bool foot=Layout==4;
                SizeGrid(root,foot?"60 46 * 76 58":"60 46 78 * 58","*");
                Put(root,header);Put(root,menu,1);Put(root,Divide(stats,top:foot,bottom:!foot),foot?3:2);
                Put(root,content,foot?2:3);Put(root,controls,4);
            }
        }
        Select(0);Rate();Seek(Index);
    }
    UniformGrid Stats(bool vertical){
        var stats=new UniformGrid{Rows=vertical?7:1,Columns=vertical?1:7};
        string[] labels={"当前帧","轴向位置","最大 |Δr|","本帧候选","合并缺陷 / 真值","重建点数","仿真 Δr MAE"};
        if(Data.Job){labels[4]="合并候选";labels[6]="环线覆盖率";}
        for(int i=0;i<labels.Length;i++){
            var group=new StackPanel{VerticalAlignment=VerticalAlignment.Center,Margin=new Thickness(vertical?14:12,0,2,0)};
            group.Children.Add(T(labels[i],12,Muted));
            values[i]=Mono("",vertical?19:18.5,i==0?Accent:Ink);
            values[i].Margin=new Thickness(0,2,0,1);group.Children.Add(values[i]);
            notes[i]=T("",11,Muted);group.Children.Add(notes[i]);
            stats.Children.Add(group);
        }
        return stats;
    }
    Grid ReplayLayout(FrameworkElement image,FrameworkElement delta,FrameworkElement cloud,FrameworkElement signals){
        switch(Layout){
            case 1:return Pair(Pair(image,delta,".82* 1.18*"),Pair(cloud,signals,"1.08* .92*"),"1* 1.15*",false);
            case 2:
                var row=GridOf("*","1* 1* 1.12*");
                Put(row,image);Put(row,Divide(delta,left:true),0,1);Put(row,Divide(signals,left:true),0,2);
                return Pair(cloud,row,"1.3* 1*",false);
            case 3:return Pair(Pair(image,delta,"1.22* .78*",false),Pair(cloud,signals,"1* 1*",false),"1.22* 1*");
            case 4:return Pair(Pair(image,cloud,".98* 1.02*",false),Pair(delta,signals,".92* 1.08*",false),".78* 1.22*");
            default:return Pair(Pair(image,delta,"1* 1*"),Pair(cloud,signals,"1* 1*"),"1* 1.12*",false);
        }
    }
}
}
