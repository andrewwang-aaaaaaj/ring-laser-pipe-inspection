using System;
using System.IO;
using System.Collections.Generic;
using System.Linq;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Controls.Primitives;
using System.Windows.Media;
using System.Windows.Input;
using System.Windows.Threading;
using System.Windows.Data;
using System.Windows.Markup;
using System.Windows.Media.Imaging;
using System.Globalization;
using Microsoft.Win32;
using static Scaner.Theme;

namespace Scaner {
internal partial class Main:Window {
    public Scan Data;
    public int Index,Mode;
    public bool Truth=true;
    readonly DispatcherTimer clock=new DispatcherTimer();
    readonly List<Plots> plots=new List<Plots>();
    readonly List<Button> tabs=new List<Button>(),modes=new List<Button>();
    readonly string[] names={"检测回放","剖面与 C 扫描","缺陷台账","工况评测","算法与标定"};
    int page;
    readonly Grid root=new Grid();
    readonly ContentControl content=new ContentControl{HorizontalContentAlignment=HorizontalAlignment.Stretch,VerticalContentAlignment=VerticalAlignment.Stretch};
    readonly TextBlock[] values=new TextBlock[7],notes=new TextBlock[7];
    TextBlock elapsed,sensor,decision,info,sub;
    Button play,gt;
    Slider slider;
    ComboBox speeds;
    Grid[] pages;
    Frame F=>Data.frames[Index];
    int Last=>Data.frames.Length-1;
    readonly string[] filters={"全部","凸起","凹陷","台阶","待复核"};
    DataGrid ledger,bench;
    ComboBox ledgerFilter,trialFilter;
    TextBlock ledgerCount,trialCount;
    string currentPath;
    bool syncing;
    public Main(Scan scan=null,string file=null){
        Data=scan;currentPath=file;
        Title="3D scaner   /   管道内壁检测     2.2.1";
        Background=B(Bg);Foreground=B(Ink);
        FontFamily=new FontFamily("Microsoft YaHei UI, Segoe UI");FontSize=13;
        Width=Math.Min(1540,SystemParameters.WorkArea.Width*.96);
        Height=Math.Min(990,SystemParameters.WorkArea.Height*.94);
        MinWidth=1000;MinHeight=650;WindowStartupLocation=WindowStartupLocation.CenterScreen;
        UseLayoutRounding=true;
        using(var stream=Scan.Asset("logo.png"))Icon=Scan.Decode(stream,64);
        if(scan?.Job==true){names[3]="逐帧记录";Truth=false;}
        Index=0;
        clock.Tick+=(_,e)=>{Seek(Index==Last?0:Index+1,false);Rate();};
        PreviewKeyDown+=Keys;
        Closing+=(_,e)=>{if(!CanReplace())e.Cancel=true;};
        Closed+=(_,e)=>clock.Stop();
        Content=new Border{Child=root};
        Build();
    }
    const string Styles=@"<ResourceDictionary xmlns='http://schemas.microsoft.com/winfx/2006/xaml/presentation'
       xmlns:x='http://schemas.microsoft.com/winfx/2006/xaml'>
      <Style TargetType='Button'>
        <Setter Property='Background' Value='#1D2C3E'/><Setter Property='Foreground' Value='#E9F1FA'/>
        <Setter Property='Padding' Value='12,6'/><Setter Property='FontSize' Value='13'/>
        <Setter Property='Cursor' Value='Hand'/><Setter Property='BorderThickness' Value='0'/>
        <Setter Property='Template'><Setter.Value><ControlTemplate TargetType='Button'>
          <Border x:Name='box' Background='{TemplateBinding Background}' CornerRadius='4'
              Padding='{TemplateBinding Padding}' BorderBrush='{TemplateBinding BorderBrush}' BorderThickness='{TemplateBinding BorderThickness}'>
            <ContentPresenter HorizontalAlignment='Center' VerticalAlignment='Center'/>
          </Border>
          <ControlTemplate.Triggers>
           <Trigger Property='IsMouseOver' Value='True'><Setter TargetName='box' Property='Opacity' Value='.78'/></Trigger>
           <Trigger Property='IsPressed' Value='True'><Setter TargetName='box' Property='Opacity' Value='.56'/></Trigger>
           <Trigger Property='IsEnabled' Value='False'><Setter TargetName='box' Property='Opacity' Value='.4'/></Trigger>
          </ControlTemplate.Triggers></ControlTemplate></Setter.Value></Setter>
      </Style>
      <Style TargetType='ComboBox'>
        <Setter Property='Template'><Setter.Value><ControlTemplate TargetType='ComboBox'>
          <Grid>
            <ToggleButton Focusable='False' Cursor='Hand' Foreground='{TemplateBinding Foreground}' Background='{TemplateBinding Background}'
                IsChecked='{Binding IsDropDownOpen,RelativeSource={RelativeSource TemplatedParent},Mode=TwoWay}'>
              <ToggleButton.Template><ControlTemplate TargetType='ToggleButton'>
                <Border CornerRadius='4' Background='{TemplateBinding Background}'><TextBlock Margin='0,0,9,0'
                  VerticalAlignment='Center' HorizontalAlignment='Right' Text='▾'/></Border>
              </ControlTemplate></ToggleButton.Template>
            </ToggleButton>
            <ContentPresenter Margin='11,6,24,6' Content='{TemplateBinding SelectionBoxItem}' IsHitTestVisible='False'/>
            <Popup Name='PART_Popup' Placement='Bottom' AllowsTransparency='True' Focusable='False' IsOpen='{TemplateBinding IsDropDownOpen}'>
              <Border Background='{TemplateBinding Background}' MinWidth='{Binding ActualWidth,RelativeSource={RelativeSource TemplatedParent}}' Padding='2,4'>
                <ScrollViewer><ItemsPresenter/></ScrollViewer>
              </Border>
            </Popup>
          </Grid>
        </ControlTemplate></Setter.Value></Setter>
        <Setter Property='ItemContainerStyle'><Setter.Value><Style TargetType='ComboBoxItem'>
          <Setter Property='Padding' Value='9,5'/><Setter Property='Foreground' Value='#E9F1FA'/>
          <Setter Property='Template'><Setter.Value><ControlTemplate TargetType='ComboBoxItem'>
            <Border Background='{TemplateBinding Background}' Padding='{TemplateBinding Padding}'><ContentPresenter/></Border>
          </ControlTemplate></Setter.Value></Setter>
          <Style.Triggers><Trigger Property='IsHighlighted' Value='True'>
            <Setter Property='Background' Value='#314A61'/><Setter Property='Foreground' Value='#FFCF7D'/>
          </Trigger></Style.Triggers>
        </Style></Setter.Value></Setter>
      </Style>
      <Style TargetType='Slider'>
        <Setter Property='Cursor' Value='Hand'/>
        <Setter Property='Template'><Setter.Value><ControlTemplate TargetType='Slider'>
          <Grid Background='Transparent' Height='32'>
            <Track x:Name='PART_Track' Height='30'>
              <Track.DecreaseRepeatButton><RepeatButton Command='Slider.DecreaseLarge' Focusable='False'>
                <RepeatButton.Template><ControlTemplate TargetType='RepeatButton'>
                  <Border Background='#314A61' Height='4'/>
                </ControlTemplate></RepeatButton.Template>
              </RepeatButton></Track.DecreaseRepeatButton>
              <Track.Thumb><Thumb Width='14' Height='18' Cursor='Hand'>
                <Thumb.Template><ControlTemplate TargetType='Thumb'>
                  <Ellipse Width='14' Height='14' Fill='#314A61'/>
                </ControlTemplate></Thumb.Template>
              </Thumb></Track.Thumb>
              <Track.IncreaseRepeatButton><RepeatButton Command='Slider.IncreaseLarge' Focusable='False'>
                <RepeatButton.Template><ControlTemplate TargetType='RepeatButton'>
                  <Border Background='#C3D2E4' Opacity='.35' Height='4'/>
                </ControlTemplate></RepeatButton.Template>
              </RepeatButton></Track.IncreaseRepeatButton>
            </Track>
          </Grid>
        </ControlTemplate></Setter.Value></Setter>
      </Style>
      <Style TargetType='DataGridColumnHeader'>
        <Setter Property='Background' Value='#223347'/><Setter Property='Foreground' Value='#C3D2E4'/>
        <Setter Property='Padding' Value='10,10'/><Setter Property='BorderThickness' Value='0'/>
        <Setter Property='FontWeight' Value='SemiBold'/>
      </Style>
      <Style TargetType='DataGridCell'>
        <Setter Property='Padding' Value='10,7'/><Setter Property='BorderThickness' Value='0'/>
        <Setter Property='Template'><Setter.Value><ControlTemplate TargetType='DataGridCell'>
          <Border Background='{TemplateBinding Background}' Padding='{TemplateBinding Padding}'><ContentPresenter VerticalAlignment='Center'/></Border>
        </ControlTemplate></Setter.Value></Setter>
        <Style.Triggers><Trigger Property='IsSelected' Value='True'>
          <Setter Property='Background' Value='#314A61'/><Setter Property='Foreground' Value='#FFCF7D'/>
        </Trigger></Style.Triggers>
      </Style>
    </ResourceDictionary>";
    static TextBlock T(string text="",double size=13,string color=Ink,bool bold=false)=>new TextBlock{
        Text=text,Foreground=B(color),FontSize=size,FontWeight=bold?FontWeights.SemiBold:FontWeights.Normal,
        VerticalAlignment=VerticalAlignment.Center,TextTrimming=TextTrimming.CharacterEllipsis};
    static TextBlock Mono(string text="",double size=14,string color=Ink){
        var x=T(text,size,color,true);x.FontFamily=new FontFamily("Consolas, Microsoft YaHei UI");return x;
    }
    static Button Btn(string label,Action action,bool hot=false){
        var b=new Button{Content=label,VerticalAlignment=VerticalAlignment.Center,Margin=new Thickness(3,0,3,0)};
        if(hot)Active(b,true);
        if(action!=null)b.Click+=(_,e)=>action();
        return b;
    }
    static void Active(Button b,bool yes){b.Background=B(yes?Accent:Dim);b.Foreground=B(yes?OnAccent:Ink);b.FontWeight=yes?FontWeights.Bold:FontWeights.Normal;}
    static ComboBox Choice(string[] labels,int i=0){
        return new ComboBox{ItemsSource=labels,SelectedIndex=i,Padding=new Thickness(8,5,8,5),Margin=new Thickness(4,0,4,0),
            Foreground=B(Ink),Background=B(Dim),MinWidth=80,VerticalAlignment=VerticalAlignment.Center};
    }
    static Grid GridOf(string rows,string cols="*"){
        var g=new Grid();SizeGrid(g,rows,cols);return g;
    }
    static void SizeGrid(Grid g,string rows,string cols){
        GridLength Size(string s)=>s.EndsWith("*")?new GridLength(s=="*"?1:double.Parse(s.TrimEnd('*'),CultureInfo.InvariantCulture),GridUnitType.Star):new GridLength(double.Parse(s));
        foreach(string s in rows.Split(' '))g.RowDefinitions.Add(new RowDefinition{Height=Size(s)});
        foreach(string s in cols.Split(' '))g.ColumnDefinitions.Add(new ColumnDefinition{Width=Size(s)});
    }
    static void Put(Grid g,UIElement c,int row=0,int col=0,int span=1){
        Grid.SetRow(c,row);Grid.SetColumn(c,col);Grid.SetColumnSpan(c,span);g.Children.Add(c);
    }
    static StackPanel Row(params UIElement[] list){
        var r=new StackPanel{Orientation=Orientation.Horizontal,VerticalAlignment=VerticalAlignment.Center};
        foreach(var c in list)r.Children.Add(c);return r;
    }
    static Grid Bar(UIElement left,FrameworkElement right){
        var g=new Grid();
        g.ColumnDefinitions.Add(new ColumnDefinition());
        g.ColumnDefinitions.Add(new ColumnDefinition{Width=GridLength.Auto});
        right.HorizontalAlignment=HorizontalAlignment.Right;
        Put(g,left);Put(g,right,0,1);return g;
    }
    static Border Box(UIElement child,double pad=12)=>new Border{
        Padding=new Thickness(pad,4,pad,7),Child=child};
    static Border Card(string title,UIElement child,FrameworkElement right=null){
        var g=GridOf("34 *");
        var top=Bar(T(title,14.5,Ink,true),right??T(""));
        Put(g,top);Put(g,child,1);
        return Box(g);
    }
    Plots Plot(string name){
        var plot=new Plots(this,name);plots.Add(plot);return plot;
    }
    Border Transport(){
        var bottom=GridOf("*","352 * 210");
        play=Btn("▶  播放",TogglePlay,true);play.MinWidth=80;play.IsEnabled=Last>0;
        var prev=Btn("‹ 上一缺陷",()=>Jump(-1));var next=Btn("下一缺陷 ›",()=>Jump(1));
        prev.IsEnabled=next.IsEnabled=Data.Stops.Length>0;
        Put(bottom,Row(play,prev,next,Btn("‹",()=>Step(-1)),Btn("›",()=>Step(1))));
        slider=new Slider{Minimum=0,Maximum=Last,Value=Index,TickFrequency=1,IsSnapToTickEnabled=true,
            IsMoveToPointEnabled=true,VerticalAlignment=VerticalAlignment.Center,Margin=new Thickness(8,0,12,0)};
        slider.ValueChanged+=(_,e)=>{if(!syncing)Seek((int)Math.Round(slider.Value));};
        var track=new Grid();
        track.Children.Add(slider);
        var marks=new Canvas{IsHitTestVisible=false,VerticalAlignment=VerticalAlignment.Center,Height=32};
        marks.SizeChanged+=(_,e)=>{
            marks.Children.Clear();
            foreach(int n in Data.Stops){
                var tick=new System.Windows.Shapes.Rectangle{Width=2,Height=6,Fill=B(Gold)};
                Canvas.SetLeft(tick,14+Math.Max(0,marks.ActualWidth-34)*n/Math.Max(1,Last));Canvas.SetTop(tick,2);marks.Children.Add(tick);
            }
        };
        track.Children.Add(marks);
        slider.ToolTip="短线标出缺陷位置 · 点击或拖动定位";
        Put(bottom,track,0,1);
        speeds=Choice(new[]{"0.5 ×","1 ×","2 ×","4 ×"},1);speeds.SelectionChanged+=(_,e)=>Rate();
        elapsed=Mono("",13.5);elapsed.Margin=new Thickness(8,0,0,0);
        Put(bottom,Row(speeds,elapsed),0,2);
        return Divide(bottom,top:true);
    }
    Grid Replay(){
        var image=Card("环光图像",Plot("camera"),T("环线提取",11.5,Muted));
        var delta=Card("径向偏差   Δr / mm",Plot("delta"),T("环向角 0° — 360°",11.5,Muted));
        var cloud=Plot("cloud");var md=Row();
        for(int i=0;i<3;i++){
            int k=i;var b=Btn(new[]{"累计","近 24 帧","单帧"}[i],()=>SetMode(k));
            b.Padding=new Thickness(8,3,8,3);b.FontSize=12;md.Children.Add(b);modes.Add(b);
        }
        SetMode(0);
        var cloudBox=GridOf("* 22");
        Put(cloudBox,cloud);
        Put(cloudBox,Bar(T("拖动旋转 · 滚轮缩放 · 双击复位",11,Muted),Row(T("● 凹陷   ",11,Blue),T("● 凸起   ",11,Gold),T("● 台阶",11,Ink))),1);
        var points=Card("管壁三维点云",cloudBox,md);
        var sensors=GridOf("26 24 *");
        decision=T("",13.5,Gold,true);sensor=Mono("",12.5,Ink);
        decision.SizeChanged+=(_,e)=>UpdateReadout();
        Put(sensors,decision);Put(sensors,sensor,1);Put(sensors,Plot("speed"),2);
        var signals=Card("判定与同步信号",sensors,T(Data.Job?"加速度 m/s²   ·   Δr / mm":"加速度 m/s²   ·   轮速 m/s",11,Muted));
        return ReplayLayout(image,delta,points,signals);
    }
    Grid Profiles(){
        var g=GridOf("1.25* 1*","* *");
        Put(g,Card("管壁展开图   /   C 扫描",Plot("map"),T("横轴为轴向位置 (mm)  ·  点击定位  ·  悬停读数",12,Muted)),0,0,2);
        var chart=Plot("profile");var zoom=Plot("zoom");var trend=Plot("trend");
        var detail=new Grid();detail.Children.Add(localProfile?zoom:chart);
        var change=Btn(localProfile?"返回完整剖面":"查看局部 ±45°",null);
        change.Click+=(_,e)=>{
            bool toLocal=localProfile=!localProfile;detail.Children.Clear();
            detail.Children.Add(toLocal?zoom:chart);change.Content=toLocal?"返回完整剖面":"查看局部 ±45°";
        };
        Put(g,Card("截面半径 / 局部 Δr  (mm)",detail,change),1);
        Put(g,Card("轴向峰值   |Δr| / mm",trend,T("点击曲线定位   ·   横轴 z / mm",11.5,Muted)),1,1);
        return g;
    }
    DataGrid Table(params string[] columns){
        var table=new DataGrid{IsReadOnly=true,AutoGenerateColumns=false,GridLinesVisibility=DataGridGridLinesVisibility.Horizontal,
            HorizontalGridLinesBrush=B(Line),Background=B(Bg),BorderThickness=new Thickness(0),RowBackground=B(Bg),
            AlternatingRowBackground=B("#192635"),Foreground=B(Ink),HeadersVisibility=DataGridHeadersVisibility.Column,
            FontSize=12.5,RowHeight=36,CanUserAddRows=false,CanUserDeleteRows=false,SelectionMode=DataGridSelectionMode.Single,
            SelectionUnit=DataGridSelectionUnit.FullRow,ColumnWidth=new DataGridLength(1,DataGridLengthUnitType.Star)};
        foreach(var entry in columns){
            var a=entry.Split('|');
            var bind=new Binding(a[0]){TargetNullValue="—",Mode=BindingMode.OneWay};
            if(a.Length>2)bind.StringFormat="{0:"+a[2]+"}";
            table.Columns.Add(new DataGridTextColumn{Header=a[1],Binding=bind,Width=new DataGridLength(1,DataGridLengthUnitType.Star),MinWidth=a[1].Length>3?96:75,SortMemberPath=a[0]});
        }
        return table;
    }
    Grid LedgerPage(){
        var g=GridOf("55 *");
        ledger=Data.Job?Table("No|编号","Found|候选类型","Z|位置 mm|F2","Angle|环向角 °|F2","Amp|幅值 mm|F3","Count|帧数","Score|评分|F2","Status|状态","FrameNo|定位帧"):Table("No|编号","Type|真值类型","Found|检测类型","TrueZ|真值 z|F1","Z|检测 z|F1","Angle|角度 °|F2",
            "Amp|幅值 mm|F3","AmpErr|幅值差|F3","AngleErr|角差 °|F2","Count|帧数","Score|评分|F2","Status|状态","FrameNo|定位帧");
        ledgerCount=T("",12,Muted);ledgerFilter=Choice(filters);
        ledgerFilter.SelectionChanged+=(_,e)=>FilterLedger();FilterLedger();
        Action view=()=>{if(ledger.SelectedItem is Record r){Seek(r.FrameNo-1);Select(0);}};
        ledger.MouseDoubleClick+=(_,e)=>{
            if(ItemsControl.ContainerFromElement(ledger,e.OriginalSource as DependencyObject) is DataGridRow)view();
        };
        Put(g,Bar(Row(T("  缺陷筛选    "),ledgerFilter,ledgerCount),Row(Btn("定位所选帧",view,true),Btn("导出完整台账",SaveCsv))));
        Put(g,Card(Data.Job?"待复核候选":"检测与真值对照",ledger,T("距离单位 mm  ·  点击表头排序，双击行定位",12,Muted)),1);
        return g;
    }
    void FilterLedger(){
        var list=Data.Ledger.Where(r=>ledgerFilter.SelectedIndex==0||(ledgerFilter.SelectedIndex==4?r.Status!="匹配":r.Type==filters[ledgerFilter.SelectedIndex])).ToList();
        ledger.ItemsSource=list;if(list.Count>0)ledger.SelectedIndex=0;
        ledgerCount.Text=Data.Job?$"   {list.Count} 条    ·    无参考真值":$"   {list.Count} 条     /     全程匹配 {Data.Ledger.Count(x=>x.Status=="匹配")} 处";
    }
    Grid BenchPage(){
        var g=GridOf("68 0.85* 44 *");
        var matched=Data.trials.Where(r=>r.detected==1).ToArray();
        var groups=Data.trials.GroupBy(r=>r.trial).ToList();
        int pass=groups.Count(t=>t.Count()==3&&t.All(x=>x.detected==1));
        var top=new UniformGrid{Columns=5,Rows=1};
        void Item(string name,string value,string color=Ink){
            var p=new StackPanel{VerticalAlignment=VerticalAlignment.Center};
            p.Children.Add(T(name,12,Muted));p.Children.Add(Mono(value,19,color));top.Children.Add(Box(p));
        }
        Item("整组匹配",$"{pass} / {groups.Count}");
        Item("缺陷匹配",$"{matched.Length} / {Data.trials.Length}",Mint);
        Item("幅值 MAE",matched.Length==0?"—":$"{matched.Average(t=>t.amp_err):F4} mm");
        Item("环向角 MAE",matched.Length==0?"—":$"{matched.Average(t=>t.theta_err):F4}°");
        Item("角度定位",$"{Data.trials.Count(t=>t.located==1)} / {Data.trials.Length}");
        Put(g,top);
        Put(g,Card("分类型匹配与幅值误差",Plot("bench"),T("每个点表示一次匹配  ·  悬停查看样本",11,Muted)),1);
        bench=Table("Group|组号","Diameter|管径 mm|F2","Type|预设类型","Found|检测类型","TrueAngle|真值角 °|F2","Angle|检测角 °|F2",
            "TrueAmp|真值幅值|F3","Amp|检测幅值|F3","AngleErr|角差 °|F2","AmpErr|幅值差|F3","Status|状态");
        trialFilter=Choice(filters);trialCount=T("",12,Muted);
        trialFilter.SelectionChanged+=(_,e)=>FilterBench();FilterBench();
        Put(g,Bar(Row(T("  样本筛选    "),trialFilter,trialCount),Btn("导出全部评测",SaveCsv)),2);
        Put(g,Card("随机工况 · 单帧验证",bench,T("角度误差 ≤ 12° 且类型正确计为匹配，误差统计仅含匹配项",12,Muted)),3);
        return g;
    }
    void FilterBench(){
        var list=Data.trials.Where(r=>trialFilter.SelectedIndex==0||(trialFilter.SelectedIndex==4?r.detected==0:r.Type==filters[trialFilter.SelectedIndex])).ToList();
        bench.ItemsSource=list;trialCount.Text=$"   {list.Count} 个样本    ·    {list.Count(t=>t.detected==1)} 个匹配";
    }
    Grid Algorithm(){
        var g=GridOf("*","* *");
        var c=Data.meta.camera;var cone=Data.meta.cone;var p=Data.meta.pipe;
        FrameworkElement Lines(params string[] lines){
            var stack=new StackPanel();
            for(int i=0;i<lines.Length;i++){
                var t=T(lines[i],i%2==0?14:13,i%2==0?Mint:Ink,i%2==0);
                t.TextWrapping=TextWrapping.Wrap;t.Margin=new Thickness(4,i%2==0?13:4,9,3);
                stack.Children.Add(t);
            }
            return new ScrollViewer{Content=stack,VerticalScrollBarVisibility=ScrollBarVisibility.Auto};
        }
        Put(g,Card("几何反演与识别",Lines(
            "01    环线提取","径向按 0.5 px 采样，平滑后通过抛物线估计峰值。弱响应角段采用圆周插值和中值滤波。",
            "02    标定与拼接","根据锥镜模型换算半径 r = (ρ − b) / a，按轴向位置拼接各帧。",
            "03    截面基准","二阶傅里叶拟合估计偏心及椭圆度。用内点残差的 MAD 估计噪声，按 3.5 倍稳健标准差剔除离群点。",
            "04    径向偏差","Δr = r − 基准。检测阈值取 0.34 mm 和 4 倍估计噪声中的较大值。正负角段分别合并，允许跨越 0°。",
            "05    分类与聚类","正段八成峰宽与半高宽之比 ≥ 0.75 时判台阶。相邻候选在轴向差 ≤ 80 mm、角差 ≤ 12° 时合并。评分为启发式值。")));
        if(Data.Job){
            Put(g,Card("任务与标定参数",Lines(
                "图像任务",$"{Data.name}   ·   {Last+1} 帧   ·   跳过 {Data.rejected} 帧   ·   IMU 同步 {Data.metrics.sensor_counts.imu} 帧",
                "位置来源",$"{Data.positionSource}   ·   z {Data.frames[0].z_est_mm:F1} 至 {Data.frames[Last].z_est_mm:F1} mm   ·   名义内径 {p.radius_mm*2:F1} mm",
                "标定输入",$"{c.width} × {c.height} px   ·   中心 ({c.cx:F2}, {c.cy:F2}) px\na = {cone.rho_per_mm:G5} px/mm     b = {cone.rho_offset_px:G5} px     搜索 ±{Data.searchBand:F1} px",
                "结果解释","以输入的线性标定和去畸变图像为前提。正偏差沿用模拟器的凸起标签，表示内半径增加，负偏差表示内半径减小。需结合实物核对方向。IMU 未用于位移积分或姿态修正。",
                "判定范围","候选须人工复核。帧间距过大可能漏检。弱环线缺口已插值，覆盖率低于 80% 或连续缺口超过 20° 的帧被跳过。",
                "有效图像串联 SHA-256",Data.fingerprint)),0,1);
            return g;
        }
        Put(g,Card("采集参数与适用范围",Lines(
            "仿真管道",$"{Data.name}   ·   长度 {p.length_mm:F0} mm   ·   半径 {p.radius_mm:F1} mm   ·   椭圆度 {p.ovality_mm:F2} mm",
            "相机内参",$"{c.width} × {c.height} px    fx / fy  {c.fx:F1} / {c.fy:F1}    cx / cy  {c.cx:F1} / {c.cy:F1}",
            "锥镜模型",$"半锥角 {cone.half_angle_deg:F1}°   ·   锥镜半径 {cone.cone_radius_mm:F1} mm   ·   间距 {cone.camera_to_cone_mm:F1} mm\na = {cone.rho_per_mm:F4} px/mm    b = {cone.rho_offset_px:F2} px",
            "传感器",$"图像 {Last+1} 帧    IMU {Data.metrics.sensor_counts.imu} 条    轮速 {Data.metrics.sensor_counts.odom} 条\n每帧 {Data.rays} 个角度。惯导与轮速按时间戳同步显示。",
            "结果边界","当前为离线仿真。沿用模拟器中正偏差为凸起、负偏差为凹陷的约定。内壁半径变化无法直接确定剩余壁厚。实机精度需另行标定验证。",
            "回放数据 SHA-256",Data.fingerprint)),0,1);
        return g;
    }
    void Select(int k){
        page=k;content.Content=pages[k];
        for(int i=0;i<tabs.Count;i++)NavActive(tabs[i],i==k);
        if(k>=2)Pause();
        RefreshPlots();
    }
    void ToggleTruthState(){gt.Foreground=B(Truth?Mint:Muted);gt.Content=Truth?"● 真值叠加":"○ 真值隐藏";}
    void ToggleTruth(){if(Data.Job)return;Truth=!Truth;ToggleTruthState();RefreshPlots();}
    void SetMode(int k){Mode=k;for(int i=0;i<modes.Count;i++)Active(modes[i],i==k);RefreshPlots();}
    void RefreshPlots(){foreach(var p in plots)p.InvalidateVisual();}
    public void Seek(int k,bool pause=true){
        if(pause)Pause();
        Index=Math.Max(0,Math.Min(k,Last));syncing=true;slider.Value=Index;syncing=false;
        var f=F;
        values[0].Text=$"{Index+1:000} / {Last+1:000}";notes[0].Text=$"{f.t_s:F1} 秒";
        values[1].Text=$"{f.z_est_mm:F1} mm";notes[1].Text=$"偏差 {f.z_est_mm-f.z_true_mm:+0.00;-0.00;0} mm";
        values[2].Text=$"{f.peak_mm:F3} mm";notes[2].Text="阈值下限 0.34 mm";
        values[3].Text=f.detections.Length.ToString();values[3].Foreground=B(f.detections.Length>0?Gold:Mint);
        notes[3].Text=f.detections.Length>0?"发现候选":"未超阈值";
        values[4].Text=$"{Data.defects.Length} / {Data.meta.gt_defects.Length}";notes[4].Text=$"匹配 {Data.Ledger.Count(x=>x.Status=="匹配")} 处";
        values[5].Text=$"{Data.metrics.point_count:N0}";notes[5].Text=$"每帧 {Data.rays} 点";
        values[6].Text=$"{Data.metrics.delta_mae_mm:F5} mm";notes[6].Text=$"RMSE {Data.metrics.delta_rmse_mm:F5}";
        if(Data.Job){
            notes[1].Text=Data.positionSource;notes[2].Text=$"阈值 {f.threshold:F3} mm";
            values[4].Text=Data.defects.Length.ToString();notes[4].Text="待人工复核";
            values[6].Text=f.Coverage;notes[6].Text=f.hasImu?"IMU 已同步":"无同步 IMU";
        }
        elapsed.Text=$"{f.t_s:F1} / {Data.frames[Last].t_s:F1} s";
        UpdateReadout();
        RefreshPlots();
    }
    void UpdateReadout(){
        var f=F;
        var d=f.detections.OrderByDescending(x=>Math.Abs(x.amplitude_mm)).FirstOrDefault();
        decision.Text=d==null?"本帧未检测到超阈值角段":$"{d.Label}     θ {d.theta_deg:F2}°     z {d.z_mm:F1} mm     Δr {d.amplitude_mm:+0.000;-0.000;0} mm     评分 {d.confidence:F2}";
        decision.Foreground=B(d==null?Mint:ColorOf(d));decision.ToolTip=decision.Text;
        double width=decision.ActualWidth;
        if(d!=null&&width<425)
            decision.Text=width<335?$"{d.Label}    θ {d.theta_deg:F1}°    Δr {d.amplitude_mm:+0.000;-0.000;0} mm":
                $"{d.Label}    {d.theta_deg:F1}°    Δr {d.amplitude_mm:+0.000;-0.000;0} mm    评分 {d.confidence:F2}";
        sensor.Text=$"ax {f.imu.ax:F3}    ay {f.imu.ay:F3}    az {f.imu.az:F3}    v {f.odom.vx_mps:F4} m/s";
        if(Data.Job){
            sensor.Text=f.hasImu?$"ax {f.imu.ax:F3}  ay {f.imu.ay:F3}  az {f.imu.az:F3}":"无同步 IMU   ·   "+Data.positionSource;
            sensor.ToolTip=f.origin+(f.hasImu?$"\n角速度 rad/s    {f.imu.gx:F4}    {f.imu.gy:F4}    {f.imu.gz:F4}":"");
            return;
        }
        string original=sensor.Text;
        if(width<360)sensor.Text=$"ax {f.imu.ax:F3}   ay {f.imu.ay:F3}   v {f.odom.vx_mps:F3}";
        sensor.ToolTip=original+"\n"+$"角速度 (rad/s)    {f.imu.gx:F4}   {f.imu.gy:F4}   {f.imu.gz:F4}\n左轮 {f.odom.left_vel_mps:F4} m/s    右轮 {f.odom.right_vel_mps:F4} m/s\n里程 {f.odom.distance_m:F3} m    偏航 {f.odom.yaw_rad*180/Math.PI:F2}°";
    }
    void Jump(int dir){
        if(Data.Stops.Length==0)return;
        if(page>1)Select(0);
        int target=dir>0?Data.Stops.Where(k=>k>Index).DefaultIfEmpty(Data.Stops.First()).First():
            Data.Stops.Where(k=>k<Index).DefaultIfEmpty(Data.Stops.Last()).Last();
        Seek(target);
    }
    void Step(int n){Seek(Index+n);}
    void Pause(){clock.Stop();if(play!=null)play.Content="▶  播放";}
    void Rate(){
        if(speeds.SelectedIndex<0||Last==0)return;
        int k=Math.Min(Index,Last-1);
        double gap=Data.frames[k+1].t_s-Data.frames[k].t_s;
        clock.Interval=TimeSpan.FromSeconds(Clamp(gap/new[]{.5,1,2,4}[speeds.SelectedIndex],.02,60));
    }
    void TogglePlay(){if(Last==0)return;if(clock.IsEnabled){Pause();return;}if(page>1)Select(0);Rate();play.Content="Ⅱ  暂停";clock.Start();}
    void Keys(object sender,KeyEventArgs e){
        if(Keyboard.Modifiers==ModifierKeys.Control){
            if(e.Key==Key.N){e.Handled=true;Acquire();}
            else if(e.Key==Key.O){e.Handled=true;Open();}
            else if(e.Key==Key.W&&Data!=null){e.Handled=true;EndTask();}
            return;
        }
        if(Keyboard.Modifiers!=ModifierKeys.None)return;
        if(Data==null){if(e.Key==Key.H){e.Handled=true;Help();}return;}
        if(speeds.IsDropDownOpen||ledgerFilter.IsDropDownOpen||trialFilter.IsDropDownOpen)return;
        if(e.Key>=Key.D1&&e.Key<=Key.D5)Select((int)e.Key-(int)Key.D1);
        else switch(e.Key){
            case Key.Space:TogglePlay();break; case Key.Left:Step(-1);break;case Key.Right:Step(1);break;
            case Key.Home:Seek(0);break;case Key.End:Seek(Last);break;case Key.G:ToggleTruth();break;
            case Key.C:SetMode((Mode+1)%3);break;case Key.H:Help();break;
            case Key.PageDown:Jump(1);break;case Key.PageUp:Jump(-1);break;default:return;
        }
        e.Handled=true;
    }
    void Help(){
        Pause();
        MessageBox.Show(this,"新建检测    选择图像目录、实时目录或局域网 TCP。\n计算完成后点击查看结果，可保存 .rscan 任务。\n\nCtrl+N 新建检测    Ctrl+O 打开任务    Ctrl+W 关闭任务\n1 – 5    切换工作区\n空格    播放或暂停\n← / →    逐帧回放\nHome / End    首帧或末帧\nPageUp / PageDown    上一处或下一处缺陷\nG    真值叠加      C    点云范围\n\n点云可用鼠标拖动、滚轮缩放，双击复位。\n展开图和轴向趋势支持点击定位。台账支持双击定位。\n\nCSV 导出当前剖面、完整台账或全部工况（检测任务导出逐帧记录）。PDF 包含当前帧和完整缺陷记录。\n每次启动均为空白，使用“打开任务”加载已保存的 .rscan 文件。","3D scaner  2.2.1   ·   使用帮助");
    }
    void Open(){
        Pause();
        var dialog=new OpenFileDialog{Filter="管道扫描数据 (*.rscan)|*.rscan"};
        if(dialog.ShowDialog(this)==true)OpenTask(dialog.FileName);
    }
    void OpenTask(string file){
        try{
            var scan=Scan.Load(file);
            if(CanReplace())ReplaceWindow(new Main(scan,file));
        }catch(Exception ex){MessageBox.Show(this,"无法打开扫描数据。请检查版本和内容。\n"+ex.Message);}
    }
    void EndTask(){
        Pause();
        if(CanReplace())ReplaceWindow(new Main());
    }
    void ReplaceWindow(Main next){
        next.Width=Width;next.Height=Height;
        if(WindowState==WindowState.Normal){
            next.WindowStartupLocation=WindowStartupLocation.Manual;next.Left=Left;next.Top=Top;
        }
        next.WindowState=WindowState;
        next.Show();Application.Current.MainWindow=next;unsaved=false;Close();
    }
}
}
