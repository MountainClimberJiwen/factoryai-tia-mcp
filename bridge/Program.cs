// TiaBridge — TIA Portal Openness 常驻桥
// TIA Portal 没有内嵌脚本引擎，
// 因此桥是独立进程，通过 TIA Openness
// attach 到运行中的 TIA Portal（或按需启动一个），对外提供
// 行式 TCP 协议（默认 127.0.0.1:52019）。
//
// 协议（一行一个命令，UTF-8，回复以连接关闭为结束）：
//   PING                      -> PONG <bridgePid> TIA <tiaPid> | PONG <pid> NO_TIA
//   ECHO <text>               -> 原样返回
//   STARTTIA                  -> 启动带 UI 的 TIA Portal（已在运行则 attach）
//   OPEN <project.apXX>       -> 打开工程（旧版本自动走 OpenWithUpgrade）
//   CLOSE                     -> 关闭当前工程（不退出 TIA）
//   STATUS                    -> 桥/TIA/工程状态一行
//   OBJLIST                   -> 对象树（2 空格缩进；根=工程名，下挂 <设备>/Blocks|Types|Tags）
//   STAT                      -> 一次往返的变更探针：path\tkind\tlang\t指纹ticks
//   READ <path>               -> READ ok\nFORMAT scl|xml\n<文本>
//   WRITE <path> <stagefile>  -> WRITE ok | WRITE created ok（暂存文件 .scl 或 .xml）
//   DELETE <path>             -> DELETE ok
//   COMPILE [device]          -> COMPILE ok <errors> <warnings>\n 明细行
//   SAVE                      -> OK saved
//   QUIT                      -> 桥退出（不动 TIA）
//
// 错误统一回复：ERR <message>（单行）。
using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Net;
using System.Net.Sockets;
using System.Reflection;
using System.Text;
using System.Threading;

namespace TiaBridge
{
    class Program
    {
        static void Main(string[] args)
        {
            int port = 52019;
            string target = "";
            for (int i = 0; i < args.Length; i++)
            {
                if (args[i] == "--port" && i + 1 < args.Length) port = int.Parse(args[++i]);
                else if (args[i] == "--target" && i + 1 < args.Length) target = args[++i];
            }
            if (Environment.GetEnvironmentVariable("TIA_PORT") != null)
                port = int.Parse(Environment.GetEnvironmentVariable("TIA_PORT"));

            // 运行时定位 Siemens.Engineering.dll：
            // 1) 环境变量 TIA_OPENNESS_DIR  2) 常见安装路径扫描
            AppDomain.CurrentDomain.AssemblyResolve += ResolveSiemens;

            Console.OutputEncoding = Encoding.UTF8;
            Bridge.LogFile = Path.Combine(AppDomain.CurrentDomain.BaseDirectory, "tia_bridge.log");
            Bridge.Log("=== TiaBridge starting, port " + port + " ===");
            Bridge.TargetProject = target;
            try
            {
                Bridge.Run(port);
            }
            catch (Exception ex)
            {
                Bridge.Log("FATAL " + ex);
                Console.Error.WriteLine("FATAL " + ex.Message);
                Environment.Exit(1);
            }
        }

        static Assembly ResolveSiemens(object sender, ResolveEventArgs args)
        {
            var name = new AssemblyName(args.Name).Name + ".dll";
            var candidates = new List<string>();
            var envDir = Environment.GetEnvironmentVariable("TIA_OPENNESS_DIR");
            if (!string.IsNullOrEmpty(envDir)) candidates.Add(envDir);
            var envDll = Environment.GetEnvironmentVariable("TIA_OPENNESS_DLL");
            if (!string.IsNullOrEmpty(envDll) && File.Exists(envDll) &&
                Path.GetFileName(envDll).Equals(name, StringComparison.OrdinalIgnoreCase))
                return Assembly.LoadFrom(envDll);
            candidates.Add(@"C:\Program Files\Siemens\Automation\Portal V19\Bin\PublicAPI");
            candidates.Add(@"C:\Program Files\Siemens\Automation\Portal V19\PublicAPI\V19");
            candidates.Add(@"C:\Program Files\Siemens\Automation\Portal V18\PublicAPI\V18");
            candidates.Add(@"C:\Program Files\Siemens\Automation\Portal V17\PublicAPI\V17");
            candidates.Add(@"C:\Program Files\Siemens\Automation\Portal V16\PublicAPI\V16");
            foreach (var dir in candidates)
            {
                var p = Path.Combine(dir, name);
                if (File.Exists(p))
                {
                    try { return Assembly.LoadFrom(p); } catch { }
                }
            }
            return null;
        }
    }

    /// <summary>
    /// 桥本体。独立成类是关键：Main 里先注册 AssemblyResolve，
    /// 之后 JIT 本类的方法时才解析 Siemens.Engineering.dll。
    /// </summary>
    static class Bridge
    {
        public static string LogFile;
        public static string TargetProject = "";

        static readonly object _gate = new object();
        static Siemens.Engineering.TiaPortal _tia;
        static Siemens.Engineering.Project _project;
        static string _scratchDir;

        public static void Log(string msg)
        {
            var line = DateTime.Now.ToString("HH:mm:ss.fff") + " " + msg;
            Console.WriteLine(line);
            try { File.AppendAllText(LogFile, line + Environment.NewLine, Encoding.UTF8); } catch { }
        }

        public static void Run(int port)
        {
            _scratchDir = Path.Combine(Path.GetTempPath(), "tia_bridge_scratch");
            Directory.CreateDirectory(_scratchDir);

            var listener = new TcpListener(IPAddress.Loopback, port);
            listener.Start();
            Log("listening on 127.0.0.1:" + port);

            // 启动时如指定了目标工程，先连 TIA 再打开
            if (!string.IsNullOrEmpty(TargetProject))
            {
                lock (_gate)
                {
                    var err = EnsureTia(true);
                    if (err == null) err = OpenProject(TargetProject);
                    if (err != null) Log("startup: " + err);
                }
            }

            while (true)
            {
                var client = listener.AcceptTcpClient();
                ThreadPool.QueueUserWorkItem(_ => Handle(client));
            }
        }

        static void Handle(TcpClient client)
        {
            lock (_gate)   // Openness 访问串行化
            {
                try
                {
                    using (client)
                    using (var stream = client.GetStream())
                    {
                        var cmdLine = ReadLine(stream);
                        if (cmdLine == null) return;
                        Log("cmd: " + (cmdLine.Length > 120 ? cmdLine.Substring(0, 120) + "..." : cmdLine));
                        string reply = Dispatch(cmdLine);
                        var bytes = Encoding.UTF8.GetBytes(reply ?? "");
                        stream.Write(bytes, 0, bytes.Length);
                    }
                }
                catch (Exception ex)
                {
                    Log("handler error: " + ex.Message);
                    TryWrite(client, "ERR " + OneLine(ex.Message));
                }
            }
        }

        static string ReadLine(NetworkStream stream)
        {
            var buf = new List<byte>();
            var one = new byte[1];
            while (true)
            {
                int n;
                try { n = stream.Read(one, 0, 1); }
                catch { return null; }
                if (n <= 0) return null;
                if (one[0] == (byte)'\n') break;
                buf.Add(one[0]);
                if (buf.Count > 1024 * 1024) throw new InvalidOperationException("command too long");
            }
            return Encoding.UTF8.GetString(buf.ToArray()).TrimEnd('\r');
        }

        static void TryWrite(TcpClient client, string text)
        {
            try
            {
                var bytes = Encoding.UTF8.GetBytes(text);
                client.GetStream().Write(bytes, 0, bytes.Length);
            }
            catch { }
        }

        static string OneLine(string s)
        {
            return (s ?? "").Replace("\r", " ").Replace("\n", " ");
        }

        // ---------------- 命令分发 ----------------

        static string Dispatch(string cmdLine)
        {
            var sp = cmdLine.IndexOf(' ');
            var verb = (sp < 0 ? cmdLine : cmdLine.Substring(0, sp)).ToUpperInvariant();
            var rest = sp < 0 ? "" : cmdLine.Substring(sp + 1).Trim();

            switch (verb)
            {
                case "PING":
                    {
                        var err = EnsureTia(false);
                        if (err != null) return "PONG " + PidCompat.Id + " NO_TIA";
                        return "PONG " + PidCompat.Id + " TIA " + TiaPid();
                    }
                case "ECHO":
                    return rest;
                case "STARTTIA":
                    {
                        var err = EnsureTia(true);
                        return err ?? ("STARTTIA ok TIA " + TiaPid());
                    }
                case "OPEN":
                    {
                        var err = EnsureTia(true) ?? OpenProject(rest);
                        return err ?? ("OPEN ok " + _project.Name);
                    }
                case "CLOSE":
                    {
                        if (_project == null) return "ERR no project open";
                        _project.Close(); _project = null;
                        return "CLOSE ok";
                    }
                case "STATUS":
                    return Status();
                case "OBJLIST":
                    return ObjList();
                case "STAT":
                    return Stat();
                case "READ":
                    return Read(rest);
                case "WRITE":
                    return WriteCmd(rest);
                case "DELETE":
                    return Delete(rest);
                case "COMPILE":
                    return Compile(rest);
                case "SAVE":
                    {
                        var err = RequireProject();
                        if (err != null) return err;
                        _project.Save();
                        return "OK saved";
                    }
                case "QUIT":
                    Log("QUIT received");
                    Environment.Exit(0);
                    return "bye";
                default:
                    return "ERR unknown command: " + verb;
            }
        }

        // ---------------- TIA 连接管理 ----------------

        static string EnsureTia(bool startIfMissing)
        {
            try
            {
                if (_tia != null) return null;
                var procs = Siemens.Engineering.TiaPortal.GetProcesses();
                if (procs != null && procs.Count > 0)
                {
                    _tia = procs[0].Attach();
                    Log("attached to TIA pid " + TiaPid());
                    return null;
                }
                if (!startIfMissing) return "NO_TIA";
                Log("starting new TIA Portal (with UI)...");
                _tia = new Siemens.Engineering.TiaPortal(Siemens.Engineering.TiaPortalMode.WithUserInterface);
                Log("TIA started, pid " + TiaPid());
                return null;
            }
            catch (Exception ex)
            {
                _tia = null;
                return "ERR tia connect: " + OneLine(ex.Message);
            }
        }

        static string TiaPid()
        {
            try { return _tia.GetCurrentProcess().Id.ToString(); }
            catch { return "?"; }
        }

        static string RequireProject()
        {
            var err = EnsureTia(false);
            if (err != null) return "ERR no TIA Portal running (STARTTIA first)";
            if (_project == null) return "ERR no project open (OPEN <path.apXX> first)";
            return null;
        }

        static string OpenProject(string path)
        {
            if (string.IsNullOrEmpty(path)) return "ERR OPEN needs a project path";
            if (!File.Exists(path)) return "ERR project file not found: " + path;
            try
            {
                if (_project != null)
                {
                    if (_project.Path.FullName.Equals(new FileInfo(path).FullName, StringComparison.OrdinalIgnoreCase))
                        return null; // 已打开同一个工程
                    return "ERR another project open: " + _project.Path.FullName + "（先 CLOSE）";
                }
                Log("opening project: " + path);
                _project = _tia.Projects.OpenWithUpgrade(new FileInfo(path));
                Log("project opened: " + _project.Path.FullName);
                return null;
            }
            catch (Exception ex)
            {
                _project = null;
                return "ERR open: " + OneLine(ex.Message);
            }
        }

        static string Status()
        {
            var err = EnsureTia(false);
            if (err != null) return "STATUS no_tia";
            var sb = new StringBuilder("STATUS tia_pid=" + TiaPid());
            if (_project != null)
            {
                sb.Append(" project=").Append(_project.Path.FullName);
                sb.Append(" plcs=").Append(FindPlcs().Count);
            }
            else sb.Append(" project=(none)");
            return sb.ToString();
        }

        // ---------------- PLC 设备定位 ----------------

        class PlcCtx
        {
            public Siemens.Engineering.HW.Device Device;
            public Siemens.Engineering.SW.PlcSoftware Sw;
        }

        static List<PlcCtx> FindPlcs()
        {
            var list = new List<PlcCtx>();
            if (_project == null) return list;
            foreach (var device in _project.Devices)
            {
                var sw = FindPlcSoftware(device);
                if (sw != null)
                    list.Add(new PlcCtx { Device = device, Sw = sw });
            }
            return list;
        }

        static Siemens.Engineering.SW.PlcSoftware FindPlcSoftware(Siemens.Engineering.HW.Device device)
        {
            foreach (var item in device.DeviceItems)
            {
                var sw = PlcFromItem(item);
                if (sw != null) return sw;
            }
            return null;
        }

        static Siemens.Engineering.SW.PlcSoftware PlcFromItem(Siemens.Engineering.HW.DeviceItem item)
        {
            try
            {
                var container = item.GetService<Siemens.Engineering.HW.Features.SoftwareContainer>();
                var sw = container != null ? container.Software as Siemens.Engineering.SW.PlcSoftware : null;
                if (sw != null) return sw;
            }
            catch { }
            foreach (var sub in item.DeviceItems)
            {
                var sw = PlcFromItem(sub);
                if (sw != null) return sw;
            }
            return null;
        }

        static PlcCtx ResolveDevice(string seg, out string err)
        {
            err = null;
            var plcs = FindPlcs();
            if (plcs.Count == 0) { err = "ERR no PLC device in project"; return null; }
            if (string.IsNullOrEmpty(seg))
            {
                if (plcs.Count == 1) return plcs[0];
                err = "ERR multiple PLCs, path must start with device name: " +
                      string.Join(", ", plcs.Select(p => p.Device.Name).ToArray());
                return null;
            }
            var hit = plcs.FirstOrDefault(p => p.Device.Name.Equals(seg, StringComparison.OrdinalIgnoreCase));
            if (hit != null) return hit;
            if (plcs.Count == 1) return plcs[0]; // 单 PLC 时允许省略设备段
            err = "ERR device not found: " + seg;
            return null;
        }

        // ---------------- OBJLIST / STAT ----------------

        static string ObjList()
        {
            var err = RequireProject();
            if (err != null) return err;
            var sb = new StringBuilder();
            sb.Append("OBJLIST ok\n");
            sb.Append(_project.Name);
            foreach (var plc in FindPlcs())
            {
                sb.Append("\n  ").Append(plc.Device.Name);
                sb.Append("\n    Blocks");
                WalkBlocks(plc.Sw.BlockGroup, 3, sb);
                sb.Append("\n    Types");
                WalkTypes(plc.Sw.TypeGroup, 3, sb);
                sb.Append("\n    Tags");
                foreach (var t in plc.Sw.TagTableGroup.TagTables)
                    sb.Append("\n      ").Append(t.Name);
            }
            return sb.ToString();
        }

        static void WalkBlocks(Siemens.Engineering.SW.Blocks.PlcBlockGroup g, int depth, StringBuilder sb)
        {
            var pad = new string(' ', depth * 2);
            foreach (var b in g.Blocks) sb.Append("\n").Append(pad).Append(b.Name);
            foreach (var sub in g.Groups)
            {
                sb.Append("\n").Append(pad).Append(sub.Name);
                WalkBlocks(sub, depth + 1, sb);
            }
        }

        static void WalkTypes(Siemens.Engineering.SW.Types.PlcTypeGroup g, int depth, StringBuilder sb)
        {
            var pad = new string(' ', depth * 2);
            foreach (var t in g.Types) sb.Append("\n").Append(pad).Append(t.Name);
            foreach (var sub in g.Groups)
            {
                sb.Append("\n").Append(pad).Append(sub.Name);
                WalkTypes(sub, depth + 1, sb);
            }
        }

        static string Stat()
        {
            var err = RequireProject();
            if (err != null) return err;
            var sb = new StringBuilder();
            sb.Append("STAT ok");
            foreach (var plc in FindPlcs())
            {
                var dev = plc.Device.Name;
                StatBlocks(plc.Sw.BlockGroup, dev + "/Blocks", sb);
                StatTypes(plc.Sw.TypeGroup, dev + "/Types", sb);
                foreach (var t in plc.Sw.TagTableGroup.TagTables)
                    sb.Append("\n").Append(dev).Append("/Tags/").Append(t.Name)
                      .Append("\tTagTable\t-\t").Append(Ticks(t));
            }
            return sb.ToString();
        }

        static void StatBlocks(Siemens.Engineering.SW.Blocks.PlcBlockGroup g, string prefix, StringBuilder sb)
        {
            foreach (var b in g.Blocks)
            {
                string lang;
                try { lang = b.ProgrammingLanguage.ToString(); } catch { lang = "?"; }
                sb.Append("\n").Append(prefix).Append("/").Append(b.Name)
                  .Append("\t").Append(b.GetType().Name).Append("\t").Append(lang)
                  .Append("\t").Append(Ticks(b));
            }
            foreach (var sub in g.Groups)
                StatBlocks(sub, prefix + "/" + sub.Name, sb);
        }

        static void StatTypes(Siemens.Engineering.SW.Types.PlcTypeGroup g, string prefix, StringBuilder sb)
        {
            foreach (var t in g.Types)
                sb.Append("\n").Append(prefix).Append("/").Append(t.Name)
                  .Append("\tType\t-\t").Append(Ticks(t));
            foreach (var sub in g.Groups)
                StatTypes(sub, prefix + "/" + sub.Name, sb);
        }

        /// <summary>对象修改时间指纹：组合几个 ModifiedDate 属性的 ticks。</summary>
        static long Ticks(object o)
        {
            long acc = 0;
            foreach (var prop in new[] { "CodeModifiedDate", "InterfaceModifiedDate", "ModifiedDate", "StructureModified" })
            {
                try
                {
                    var pi = o.GetType().GetProperty(prop);
                    if (pi == null) continue;
                    var v = pi.GetValue(o, null);
                    if (v is DateTime) acc = acc * 31 + ((DateTime)v).Ticks;
                }
                catch { }
            }
            return acc;
        }

        // ---------------- READ ----------------

        static string Read(string path)
        {
            var err = RequireProject();
            if (err != null) return err;
            if (string.IsNullOrEmpty(path)) return "ERR READ needs a path";

            var segs = path.Split(new[] { '/' }, StringSplitOptions.RemoveEmptyEntries);
            PlcCtx plc = ResolveDevice(segs.Length > 0 ? segs[0] : "", out err);
            if (plc == null) return err;

            // 省略设备段时，segs[0] 是 Blocks/Types/Tags
            var idx = 0;
            if (plc.Device.Name.Equals(segs[0], StringComparison.OrdinalIgnoreCase)) idx = 1;
            if (idx >= segs.Length) return "ERR no textual content: device root";

            var kind = segs[idx];
            var sub = segs.Skip(idx + 1).ToArray();
            if (sub.Length == 0) return "ERR no textual content: " + kind;

            if (kind.Equals("Blocks", StringComparison.OrdinalIgnoreCase))
            {
                Siemens.Engineering.SW.Blocks.PlcBlockGroup group;
                var block = FindBlock(plc.Sw, sub, out group, out err);
                if (block == null) return err;
                return ExportObject(plc.Sw, block, sub[sub.Length - 1]);
            }
            if (kind.Equals("Types", StringComparison.OrdinalIgnoreCase))
            {
                var type = FindType(plc.Sw, sub, out err);
                if (type == null) return err;
                return ExportObject(plc.Sw, type, sub[sub.Length - 1]);
            }
            if (kind.Equals("Tags", StringComparison.OrdinalIgnoreCase))
            {
                var table = plc.Sw.TagTableGroup.TagTables.Find(sub[sub.Length - 1]);
                if (table == null) return "ERR not found: " + path;
                return ExportObject(plc.Sw, table, sub[sub.Length - 1]);
            }
            return "ERR unknown section: " + kind + "（Blocks/Types/Tags）";
        }

        static Siemens.Engineering.SW.Blocks.PlcBlock FindBlock(
            Siemens.Engineering.SW.PlcSoftware sw, string[] segs,
            out Siemens.Engineering.SW.Blocks.PlcBlockGroup group, out string err)
        {
            err = null;
            group = sw.BlockGroup;
            for (int i = 0; i < segs.Length - 1; i++)
            {
                var sub = group.Groups.Find(segs[i]);
                if (sub == null) { err = "ERR not found: group " + segs[i]; return null; }
                group = sub;
            }
            var b = group.Blocks.Find(segs[segs.Length - 1]);
            if (b == null) { err = "ERR not found: " + string.Join("/", segs); return null; }
            return b;
        }

        static Siemens.Engineering.SW.Types.PlcType FindType(
            Siemens.Engineering.SW.PlcSoftware sw, string[] segs, out string err)
        {
            err = null;
            // 注意：PlcTypeSystemGroup 与 PlcTypeUserGroup 是兄弟，统一用基类 PlcTypeGroup
            Siemens.Engineering.SW.Types.PlcTypeGroup group = sw.TypeGroup;
            for (int i = 0; i < segs.Length - 1; i++)
            {
                var sub = group.Groups.Find(segs[i]);
                if (sub == null) { err = "ERR not found: type group " + segs[i]; return null; }
                group = sub;
            }
            var t = group.Types.Find(segs[segs.Length - 1]);
            if (t == null) { err = "ERR not found: " + string.Join("/", segs); return null; }
            return t;
        }

        /// <summary>
        /// 导出对象文本：能走 SCL 源码（GenerateSource）就走源码，
        /// 否则（图形语言/实例 DB/标签表/源码导出失败）回退 XML。
        /// 标签表没有 GenerateSource，一律 XML。
        /// </summary>
        static string ExportObject(Siemens.Engineering.SW.PlcSoftware sw,
                                   Siemens.Engineering.IEngineeringObject obj, string name)
        {
            var gen = obj as Siemens.Engineering.SW.ExternalSources.IGenerateSource;
            var block = obj as Siemens.Engineering.SW.Blocks.PlcBlock;
            try
            {
                if (block != null && block.IsKnowHowProtected)
                    return "ERR know-how protected: " + name;
                // 实例 DB 的源码导出意义不大（内容随 FB），图形块生成不了 SCL 时会抛异常走 XML
                if (gen != null && !(block is Siemens.Engineering.SW.Blocks.InstanceDB))
                {
                    var sclFile = Path.Combine(_scratchDir,
                        "read_" + DateTime.Now.Ticks + "_" + SafeFile(name) + ".scl");
                    sw.ExternalSourceGroup.GenerateSource(
                        new List<Siemens.Engineering.SW.ExternalSources.IGenerateSource> { gen },
                        new FileInfo(sclFile));
                    var text = ReadTextFile(sclFile);
                    TryDelete(sclFile);
                    return "READ ok\nFORMAT scl\n" + text;
                }
            }
            catch (Exception ex)
            {
                Log("GenerateSource fallback to XML for " + name + ": " + OneLine(ex.Message));
            }
            return ExportXml(obj, name);
        }

        static string ExportXml(Siemens.Engineering.IEngineeringObject obj, string name)
        {
            var xmlFile = Path.Combine(_scratchDir,
                "read_" + DateTime.Now.Ticks + "_" + SafeFile(name) + ".xml");
            try
            {
                var block = obj as Siemens.Engineering.SW.Blocks.PlcBlock;
                var type = obj as Siemens.Engineering.SW.Types.PlcType;
                var table = obj as Siemens.Engineering.SW.Tags.PlcTagTable;
                if (block != null) block.Export(new FileInfo(xmlFile), Siemens.Engineering.ExportOptions.WithDefaults);
                else if (type != null) type.Export(new FileInfo(xmlFile), Siemens.Engineering.ExportOptions.WithDefaults);
                else if (table != null) table.Export(new FileInfo(xmlFile), Siemens.Engineering.ExportOptions.WithDefaults);
                else return "ERR export unsupported for " + name;
                var text = ReadTextFile(xmlFile);
                return "READ ok\nFORMAT xml\n" + text;
            }
            catch (Exception ex)
            {
                return "ERR export " + name + ": " + OneLine(ex.Message);
            }
            finally { TryDelete(xmlFile); }
        }

        // ---------------- WRITE / DELETE ----------------

        static string WriteCmd(string rest)
        {
            var err = RequireProject();
            if (err != null) return err;
            var sp = rest.LastIndexOf(' ');
            if (sp < 0) return "ERR WRITE needs: WRITE <path> <stagefile>";
            var path = rest.Substring(0, sp).Trim();
            var stageFile = rest.Substring(sp + 1).Trim();
            if (!File.Exists(stageFile)) return "ERR stage file not found: " + stageFile;

            var segs = path.Split(new[] { '/' }, StringSplitOptions.RemoveEmptyEntries);
            PlcCtx plc = ResolveDevice(segs.Length > 0 ? segs[0] : "", out err);
            if (plc == null) return err;
            var idx = 0;
            if (segs.Length > 0 && plc.Device.Name.Equals(segs[0], StringComparison.OrdinalIgnoreCase)) idx = 1;
            if (idx >= segs.Length) return "ERR WRITE path too short";
            var kind = segs[idx];
            var sub = segs.Skip(idx + 1).ToArray();
            if (sub.Length == 0) return "ERR WRITE path too short";

            var stageText = ReadTextFile(stageFile);
            bool isXml = stageFile.EndsWith(".xml", StringComparison.OrdinalIgnoreCase) ||
                         stageText.TrimStart().StartsWith("<");

            try
            {
                if (kind.Equals("Blocks", StringComparison.OrdinalIgnoreCase))
                    return WriteBlock(plc.Sw, sub, stageFile, isXml);
                if (kind.Equals("Types", StringComparison.OrdinalIgnoreCase))
                    return WriteType(plc.Sw, sub, stageFile, isXml);
                if (kind.Equals("Tags", StringComparison.OrdinalIgnoreCase))
                {
                    plc.Sw.TagTableGroup.TagTables.Import(new FileInfo(stageFile),
                        Siemens.Engineering.ImportOptions.Override);
                    return "WRITE ok";
                }
                return "ERR unknown section: " + kind;
            }
            catch (Exception ex)
            {
                return "ERR write " + path + ": " + OneLine(ex.Message);
            }
        }

        static string WriteBlock(Siemens.Engineering.SW.PlcSoftware sw, string[] segs,
                                 string stageFile, bool isXml)
        {
            var name = segs[segs.Length - 1];
            // 目标组不存在时逐级创建（MKDIR+WRITE 两步合一）
            var group = EnsureBlockGroup(sw, segs.Take(segs.Length - 1).ToArray());
            var existed = group.Blocks.Find(name) != null;

            if (isXml)
            {
                group.Blocks.Import(new FileInfo(stageFile), Siemens.Engineering.ImportOptions.Override);
                return existed ? "WRITE ok" : "WRITE created ok";
            }

            // SCL 源码：覆盖 = 先删同名块，再经 ExternalSource 生成
            var old = group.Blocks.Find(name);
            if (old != null) old.Delete();

            var esName = "TiaBridge_" + DateTime.Now.Ticks;
            var es = sw.ExternalSourceGroup.ExternalSources.CreateFromFile(esName, stageFile);
            try
            {
                var ug = group as Siemens.Engineering.SW.Blocks.PlcBlockUserGroup;
                if (ug != null)
                    es.GenerateBlocksFromSource(ug, Siemens.Engineering.SW.ExternalSources.GenerateBlockOption.KeepOnError);
                else
                    es.GenerateBlocksFromSource(Siemens.Engineering.SW.ExternalSources.GenerateBlockOption.KeepOnError);
            }
            finally
            {
                try { es.Delete(); } catch { }  // 外部源只是搬运工，不留痕
            }
            return existed ? "WRITE ok" : "WRITE created ok";
        }

        static string WriteType(Siemens.Engineering.SW.PlcSoftware sw, string[] segs,
                                string stageFile, bool isXml)
        {
            Siemens.Engineering.SW.Types.PlcTypeGroup group = sw.TypeGroup;
            for (int i = 0; i < segs.Length - 1; i++)
            {
                var sub = group.Groups.Find(segs[i]);
                if (sub == null) sub = group.Groups.Create(segs[i]);
                group = sub;
            }
            var name = segs[segs.Length - 1];
            var existed = group.Types.Find(name) != null;

            if (isXml)
            {
                group.Types.Import(new FileInfo(stageFile), Siemens.Engineering.ImportOptions.Override);
                return existed ? "WRITE ok" : "WRITE created ok";
            }
            var old = group.Types.Find(name);
            if (old != null) old.Delete();
            var esName = "TiaBridge_" + DateTime.Now.Ticks;
            var es = sw.ExternalSourceGroup.ExternalSources.CreateFromFile(esName, stageFile);
            try
            {
                var tug = group as Siemens.Engineering.SW.Types.PlcTypeUserGroup;
                if (tug != null)
                    es.GenerateBlocksFromSource(tug, Siemens.Engineering.SW.ExternalSources.GenerateBlockOption.KeepOnError);
                else
                    es.GenerateBlocksFromSource(Siemens.Engineering.SW.ExternalSources.GenerateBlockOption.KeepOnError);
            }
            finally
            {
                try { es.Delete(); } catch { }
            }
            return existed ? "WRITE ok" : "WRITE created ok";
        }

        static Siemens.Engineering.SW.Blocks.PlcBlockGroup EnsureBlockGroup(
            Siemens.Engineering.SW.PlcSoftware sw, string[] groupSegs)
        {
            // PlcBlockSystemGroup 与 PlcBlockUserGroup 是兄弟，统一用基类
            Siemens.Engineering.SW.Blocks.PlcBlockGroup group = sw.BlockGroup;
            foreach (var seg in groupSegs)
            {
                var sub = group.Groups.Find(seg);
                if (sub == null) sub = group.Groups.Create(seg);
                group = sub;
            }
            return group;
        }

        static string Delete(string path)
        {
            var err = RequireProject();
            if (err != null) return err;
            var segs = path.Split(new[] { '/' }, StringSplitOptions.RemoveEmptyEntries);
            PlcCtx plc = ResolveDevice(segs.Length > 0 ? segs[0] : "", out err);
            if (plc == null) return err;
            var idx = 0;
            if (segs.Length > 0 && plc.Device.Name.Equals(segs[0], StringComparison.OrdinalIgnoreCase)) idx = 1;
            if (idx >= segs.Length) return "ERR DELETE path too short";
            var kind = segs[idx];
            var sub = segs.Skip(idx + 1).ToArray();

            if (kind.Equals("Blocks", StringComparison.OrdinalIgnoreCase))
            {
                Siemens.Engineering.SW.Blocks.PlcBlockGroup g;
                var b = FindBlock(plc.Sw, sub, out g, out err);
                if (b == null) return err;
                b.Delete();
                return "DELETE ok";
            }
            if (kind.Equals("Types", StringComparison.OrdinalIgnoreCase))
            {
                var t = FindType(plc.Sw, sub, out err);
                if (t == null) return err;
                t.Delete();
                return "DELETE ok";
            }
            if (kind.Equals("Tags", StringComparison.OrdinalIgnoreCase))
            {
                var tb = plc.Sw.TagTableGroup.TagTables.Find(sub[sub.Length - 1]);
                if (tb == null) return "ERR not found: " + path;
                tb.Delete();
                return "DELETE ok";
            }
            return "ERR unknown section: " + kind;
        }

        // ---------------- COMPILE ----------------

        static string Compile(string deviceFilter)
        {
            var err = RequireProject();
            if (err != null) return err;
            var plcs = FindPlcs();
            if (!string.IsNullOrEmpty(deviceFilter))
                plcs = plcs.Where(p => p.Device.Name.Equals(deviceFilter, StringComparison.OrdinalIgnoreCase)).ToList();
            if (plcs.Count == 0) return "ERR no matching PLC";

            var sb = new StringBuilder();
            int totalErr = 0, totalWarn = 0;
            foreach (var plc in plcs)
            {
                Log("compiling " + plc.Device.Name + " ...");
                // PlcSoftware 不直接实现 ICompilable，编译走服务接口
                // （底层 CompileProvider 是 internal，只能按接口取）
                var comp = plc.Sw.GetService<Siemens.Engineering.Compiler.ICompilable>();
                if (comp == null) { sb.Append("\nE ").Append(plc.Device.Name).Append(" not compilable"); continue; }
                var result = comp.Compile();
                totalErr += result.ErrorCount;
                totalWarn += result.WarningCount;
                sb.Append("\n== ").Append(plc.Device.Name)
                  .Append(" state=").Append(result.State)
                  .Append(" errors=").Append(result.ErrorCount)
                  .Append(" warnings=").Append(result.WarningCount);
                AppendMessages(result.Messages, sb, 12);
            }
            return "COMPILE ok " + totalErr + " " + totalWarn + sb;
        }

        static void AppendMessages(Siemens.Engineering.Compiler.CompilerResultMessageComposition msgs,
                                   StringBuilder sb, int budget)
        {
            if (msgs == null || budget <= 0) return;
            foreach (var m in msgs)
            {
                if (budget <= 0) return;
                var state = m.State.ToString();
                if (state.IndexOf("Error", StringComparison.OrdinalIgnoreCase) >= 0 ||
                    state.IndexOf("Warning", StringComparison.OrdinalIgnoreCase) >= 0)
                {
                    var tag = state.IndexOf("Error", StringComparison.OrdinalIgnoreCase) >= 0 ? "E" : "W";
                    sb.Append("\n").Append(tag).Append(" ").Append(OneLine(m.Path))
                      .Append(" :: ").Append(OneLine(m.Description));
                    budget--;
                }
                AppendMessages(m.Messages, sb, budget);
            }
        }

        // ---------------- 工具 ----------------

        static string SafeFile(string name)
        {
            foreach (var c in Path.GetInvalidFileNameChars()) name = name.Replace(c, '_');
            return name;
        }

        static void TryDelete(string p)
        {
            try { if (File.Exists(p)) File.Delete(p); } catch { }
        }

        /// <summary>导出的源码/XML 可能是 UTF-8 或系统 ANSI，都试一下。</summary>
        static string ReadTextFile(string path)
        {
            var bytes = File.ReadAllBytes(path);
            if (bytes.Length >= 3 && bytes[0] == 0xEF && bytes[1] == 0xBB && bytes[2] == 0xBF)
                return Encoding.UTF8.GetString(bytes, 3, bytes.Length - 3);
            try
            {
                var utf8 = new UTF8Encoding(false, true);
                return utf8.GetString(bytes);
            }
            catch
            {
                return Encoding.Default.GetString(bytes);
            }
        }
    }

    static class PidCompat
    {
        // net48 没有 Environment.ProcessId
        public static int Id
        {
            get { return System.Diagnostics.Process.GetCurrentProcess().Id; }
        }
    }
}
