using System.Runtime.InteropServices;

// Native x64 tray icon. No global input hooks and no extra desktop runtime.
internal sealed class StationTray : IDisposable
{
    [StructLayout(LayoutKind.Sequential, CharSet=CharSet.Unicode)]
    private struct Notify
    {
        public uint Size;
        public nint Window;
        public uint Id,Flags,Message;
        public nint Icon;
        [MarshalAs(UnmanagedType.ByValTStr,SizeConst=128)] public string Tip;
        public uint State,Mask;
        [MarshalAs(UnmanagedType.ByValTStr,SizeConst=256)] public string Info;
        public uint Timeout;
        [MarshalAs(UnmanagedType.ByValTStr,SizeConst=64)] public string Title;
        public uint Options;
        public Guid Guid;
        public nint Balloon;
    }
    [StructLayout(LayoutKind.Sequential)]
    struct Msg { public nint Hwnd; public uint Id; public nuint W; public nint L; public uint Time; public int X,Y; public uint Private; }
    delegate nint WindowProc(nint w,uint msg,nuint a,nint b);
    [DllImport("user32.dll")] static extern nint CreateWindowExW(uint ex,[MarshalAs(UnmanagedType.LPWStr)] string cls,nint title,uint style,
        int x,int y,int width,int height,nint parent,nint menu,nint instance,nint param);
    [DllImport("user32.dll")] static extern nint SetWindowLongPtrW(nint h,int i,nint value);
    [DllImport("user32.dll")] static extern nint CallWindowProcW(nint proc,nint window,uint msg,nuint a,nint b);
    [DllImport("user32.dll")] static extern void PostQuitMessage(int code);
    [DllImport("user32.dll")] static extern int GetMessageW(out Msg m,nint window,uint min,uint max);
    [DllImport("user32.dll")] static extern nint DispatchMessageW(ref Msg m);
    [DllImport("user32.dll")] static extern bool DestroyWindow(nint window);
    [DllImport("user32.dll")] static extern nint LoadIconW(nint instance,nint name);
    [DllImport("user32.dll")] static extern bool PostMessageW(nint window,uint msg,nuint a,nint b);
    [DllImport("user32.dll")] static extern uint RegisterWindowMessageW([MarshalAs(UnmanagedType.LPWStr)]string name);
    [DllImport("user32.dll")] static extern nint CreatePopupMenu();
    [DllImport("user32.dll")] static extern bool DestroyMenu(nint menu);
    [DllImport("user32.dll")] static extern bool AppendMenuW(nint menu,uint flags,nuint id,[MarshalAs(UnmanagedType.LPWStr)]string text);
    [DllImport("user32.dll")] static extern bool GetCursorPos(out System.Drawing.Point point);
    [DllImport("user32.dll")] static extern bool SetForegroundWindow(nint window);
    [DllImport("user32.dll")] static extern uint TrackPopupMenu(nint menu,uint flags,int x,int y,int reserved,nint window,nint rect);
    [DllImport("shell32.dll")] static extern bool Shell_NotifyIconW(uint op,ref Notify icon);

    private const uint Tray=0x8020,Refresh=0x8021,Shutdown=0x8022;
    private volatile bool enabled=true,ready;
    private volatile string caption="正在检查";
    private readonly Action<string> command;
    private readonly string mode;
    private readonly Thread thread;
    private readonly WindowProc callback;
    private nint window,previous;
    private uint taskbar;
    public bool Enabled => enabled && ready;
    [System.Runtime.Versioning.SupportedOSPlatform("windows")]
    public StationTray(bool air,Action<string> command)
    {
        this.command=command;
        mode=air?"公开直播":"本机录制";
        callback=OnMessage;
        thread=new Thread(Loop){IsBackground=true,Name="Station tray"};
        thread.SetApartmentState(ApartmentState.STA);
        thread.Start();
    }

    public void Status(string text)
    {
        if(caption==text) return;
        caption=text;
        if(ready) PostMessageW(window,Refresh,0,0);
    }
    private bool Icon(uint op)
    {
        var icon=new Notify{Size=(uint)Marshal.SizeOf<Notify>(),Window=window,Id=1,Flags=7,
            Message=Tray,Icon=LoadIconW(0,enabled?32512:32515),
            Tip=$"小双 · {mode} · {(enabled?caption:"已暂停新场次")}",Info="",Title=""};
        return Shell_NotifyIconW(op,ref icon);
    }

    private nint OnMessage(nint w,uint msg,nuint a,nint b)
    {
        if(msg==Shutdown) { PostQuitMessage(0); return 0; }
        if(msg==Refresh) { ready=Icon(1) || Icon(0); return 0; }
        if(taskbar!=0 && msg==taskbar) { ready=Icon(0); return 0; }
        if(msg!=Tray) return CallWindowProcW(previous,w,msg,a,b);
        if(b!=0x205 && b!=0x202) return 0;
        var menu=CreatePopupMenu();
        try
        {
            AppendMenuW(menu,1,0,$"小双 · {mode} · {caption}");
            AppendMenuW(menu,enabled?8u:0u,1,"允许新场次");
            AppendMenuW(menu,0,2,"让小双准备收尾");
            AppendMenuW(menu,0,3,"立即停止本场");
            AppendMenuW(menu,0,4,"停止并退出工作站");
            GetCursorPos(out var point);
            SetForegroundWindow(window);
            switch(TrackPopupMenu(menu,0x102,point.X,point.Y,0,window,0))
            {
                case 1: enabled=!enabled; ready=Icon(1) || Icon(0); break;
                case 2: command("/owner-back"); break;
                case 3: command("/stop"); break;
                case 4: enabled=false; command("/quit"); break;
            }
        }
        finally { DestroyMenu(menu); PostMessageW(window,0,0,0); }
        return 0;
    }

    private void Loop()
    {
        try
        {
            window=CreateWindowExW(0,"STATIC",0,0,0,0,0,0,0,0,0,0);
            if(window==0) return;
            taskbar=RegisterWindowMessageW("TaskbarCreated");
            previous=SetWindowLongPtrW(window,-4,Marshal.GetFunctionPointerForDelegate(callback));
            if(previous==0 || !Icon(0)) return;
            ready=true;
            while(GetMessageW(out var msg,0,0,0)>0) DispatchMessageW(ref msg);
        }
        finally
        {
            if(ready) Icon(2);
            ready=false;
            if(window!=0) DestroyWindow(window);
        }
    }
    public void Dispose()
    {
        if(window!=0) PostMessageW(window,Shutdown,0,0);
        thread.Join(1500);
    }
}
