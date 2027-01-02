using System.Runtime.InteropServices;

// Sample system-wide GPU counters. Only aggregate numbers are retained.
internal sealed class WindowsUsage : IDisposable
{
    [DllImport("kernel32.dll")] static extern bool GetSystemTimes(out long idle,out long kernel,out long user);
    [DllImport("pdh.dll",ExactSpelling=true)] static extern uint PdhOpenQueryW(IntPtr source,IntPtr user,out IntPtr query);
    [DllImport("pdh.dll",CharSet=CharSet.Unicode,ExactSpelling=true)]
    static extern uint PdhAddEnglishCounterW(IntPtr query,string path,IntPtr user,out IntPtr counter);
    [DllImport("pdh.dll",ExactSpelling=true)] static extern uint PdhCollectQueryData(IntPtr query);
    [DllImport("pdh.dll",ExactSpelling=true)] static extern uint PdhGetFormattedCounterArrayW(IntPtr counter,uint format,ref uint size,out uint count,IntPtr buffer);
    [DllImport("pdh.dll",ExactSpelling=true)] static extern uint PdhCloseQuery(IntPtr query);
    [DllImport("dxgi.dll")] static extern int CreateDXGIFactory1(in Guid iid,out IntPtr factory);
    [UnmanagedFunctionPointer(CallingConvention.StdCall)] delegate int EnumAdapter(IntPtr self,uint index,out IntPtr adapter);
    [UnmanagedFunctionPointer(CallingConvention.StdCall)] delegate int GetDesc(IntPtr self,out Adapter desc);
    [StructLayout(LayoutKind.Sequential, CharSet=CharSet.Unicode)]
    struct Adapter
    {
        [MarshalAs(UnmanagedType.ByValTStr,SizeConst=128)] public string Description;
        public uint Vendor,Device,SubSystem,Revision;
        public nuint Dedicated, System, Shared;
        public uint Low, High, Flags;
    }

    static T Method<T>(IntPtr obj,int index) where T:Delegate =>
        Marshal.GetDelegateForFunctionPointer<T>(Marshal.ReadIntPtr(Marshal.ReadIntPtr(obj),IntPtr.Size*index));

    // DXGI_ADAPTER_DESC1 has a pointer-sized capacity. Win32_VideoController's
    // 32-bit AdapterRAM field truncates modern boards above 4 GB.
    static Dictionary<string,double> Capacities()
    {
        Dictionary<string,double> result=new(StringComparer.OrdinalIgnoreCase);
        var iid=new Guid("770aae78-f26f-4dba-a829-253c83d1b387");
        if(CreateDXGIFactory1(in iid,out var factory)!=0) return result;
        try
        {
            var next=Method<EnumAdapter>(factory,12); // IDXGIFactory1::EnumAdapters1
            for(uint i=0;i<32 && next(factory,i,out var adapter)==0;i++)
            {
                try
                {
                    if(Method<GetDesc>(adapter,10)(adapter,out var desc)==0 &&
                        (desc.Flags&2)==0 && desc.Dedicated>=512u*1024*1024)
                        result[$"luid_0x{desc.High:x8}_0x{desc.Low:x8}"]=desc.Dedicated;
                }
                finally { Marshal.Release(adapter); }
            }
        }
        finally { Marshal.Release(factory); }
        return result;
    }

    private IntPtr query,engines,memory;
    private long lastIdle,lastTotal;
    private readonly Dictionary<string,double> sizes = new();
    public WindowsUsage()
    {
        try
        {
            if(PdhOpenQueryW(0,0,out query)!=0) return;
            if(PdhAddEnglishCounterW(query,@"\GPU Engine(*)\Utilization Percentage",0,out engines)!=0) engines=0;
            if(PdhAddEnglishCounterW(query,@"\GPU Adapter Memory(*)\Dedicated Usage",0,out memory)!=0) memory=0;
            sizes=Capacities();
        }
        catch (Exception ex) when(ex is DllNotFoundException or EntryPointNotFoundException or COMException) { }
    }

    private static IEnumerable<(string name,double value)> Read(IntPtr counter)
    {
        if(counter==0) yield break;
        uint size=0;
        if(PdhGetFormattedCounterArrayW(counter,0x200,ref size,out _,0)!=0x800007d2 || size==0 || size>16*1024*1024) yield break;
        var buffer=Marshal.AllocHGlobal((int)size);
        try
        {
            // PDH_FMT_COUNTERVALUE_ITEM_W, Windows x64: pointer, status, padding, double.
            if(PdhGetFormattedCounterArrayW(counter,0x200,ref size,out var count,buffer)!=0 || count>size/24) yield break;
            for(int i=0;i<count;i++)
            {
                IntPtr p=buffer+i*24;
                if(Marshal.ReadInt32(p,8) is not (0 or 1)) continue;
                var name=Marshal.PtrToStringUni(Marshal.ReadIntPtr(p));
                double value=BitConverter.Int64BitsToDouble(Marshal.ReadInt64(p,16));
                if(name!=null && double.IsFinite(value) && value>=0) yield return (name,value);
            }
        }
        finally { Marshal.FreeHGlobal(buffer); }
    }

    public (int? cpu,int? gpu,int? vram) Sample()
    {
        int? cpu=null,gpu=null,vram=null;
        if(GetSystemTimes(out var idle,out var kernel,out var user))
        {
            long elapsed=kernel+user-lastTotal;
            if(elapsed>0 && lastTotal>0) cpu=Percent(100d*(elapsed-idle+lastIdle)/elapsed);
            lastIdle=idle;
            lastTotal=kernel+user;
        }
        if(query!=0 && PdhCollectQueryData(query)==0)
        {
            // Sum processes sharing one physical engine, then take the busiest engine.
            var load=new Dictionary<string,double>();
            foreach(var (name,value) in Read(engines))
            {
                int pos=name.IndexOf("luid_",StringComparison.OrdinalIgnoreCase);
                if(pos<0) continue;
                string key=name[pos..];
                load[key]=load.GetValueOrDefault(key)+value;
            }
            if(load.Count!=0) gpu=Percent(load.Values.Max());
            foreach(var (name,value) in Read(memory))
            {
                int end=name.IndexOf("_phys_",StringComparison.OrdinalIgnoreCase);
                if(end>0 && sizes.TryGetValue(name[..end],out double size))
                    vram=Math.Max(vram??0,Percent(100*value/size));
            }
        }
        return (cpu,gpu,vram);
    }
    static int Percent(double n)=>(int)Math.Round(Math.Clamp(n,0,100));
    public void Dispose(){ if(query!=0) { PdhCloseQuery(query); query=0; } }
}
