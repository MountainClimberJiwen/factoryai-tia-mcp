# factoryai-tia-mcp

> **FactoryAI** · 下一代电气自动化设备开发平台 ｜ <https://factoryai.ltd/> ｜ ljwscu@gmail.com
>

把**西门子 TIA Portal（经 TIA Openness）**的工程读写能力封装成 MCP 工具与命令行，
让 AI agent 能直接读、写、同步、编译 TIA 工程里的 SCL 代码 / 数据类型 / 变量表。

TIA Portal 没有内嵌脚本引擎，所以桥是**独立 C# 进程**（`bridge/TiaBridge.exe`），
经 TIA Openness attach 到运行中的 TIA Portal；Python 侧只管 MCP 协议与文件编排。

Python 侧零第三方依赖（只用标准库）。桥为 .NET Framework 4.8 单文件 exe。

---

## 1. 它能干什么

| 能力 | 说明 | 需要 TIA 开着吗 |
|---|---|---|
| 常驻桥读写 | attach 到运行中的 TIA Portal，socket 实时读写块/类型/变量表，毫秒级 | 需要（桥可代启动） |
| 读对象 | SCL/STL 块、UDT → **SCL 源码**；图形块/实例DB/变量表 → XML | 需要 |
| 写/建对象 | SCL 源码经 ExternalSource 生成块；XML 走 Import(Override)；目标组不存在自动建 | 需要 |
| 编译 | `plc.py compile` 直接给「N 错误, M 警告」+ 明细 | 需要 |
| 代码状态同步 | 工程内存态 → 本地 `.scl/.xml` 镜像树（`sync_state.py`） | 需要 |
| 安全推送 | dirty 检测（用户改过不推）+ 自动备份 + 落盘（`push_safe.py`） | 需要 |
| 变更探针 | STAT 一次往返比对修改时间指纹（`objstat.py`） | 需要 |
| 文件层工具 | 读写任意文本、列目录、备份工程文件 | 不需要 |

---

## 2. 架构

```
agent → socket → TiaBridge.exe（独立进程，TIA Openness attach）
                            ↓
                     TIA Portal（WithUserInterface，可被桥拉起）
```

- 桥默认监听 `127.0.0.1:52019`，行式命令协议，读到 EOF 即完整回复。
- **桥不需要管理员**，不弹 UAC（TIA 若以管理员运行，桥也需同级权限才能 attach）。
- 桥经 PowerShell `Start-Process` 分离启动，agent 任务结束桥不死。

---

## 3. 五分钟上手（新机器）

```bash
# 0) 前提：Windows 64位 + TIA Portal（含 Openness）+ Python 3.6+（无需 pip install）
cd <解压后的 tiaportal_mcp 目录>

# 1) 自检：缺什么会直接告诉你
python doctor.py

# 2) 写目标工程路径（一行，无 BOM）
echo C:\Projects\myproject\myproject.ap19 > bridge_target.txt

# 3) 启动桥（TIA 没开就加 --start-tia 拉起，并自动打开工程）
python open_bridge.py --start-tia

# 4) 拉一份代码镜像
python plc.py sync
```

跑完，`./test/plc_live/<工程名>/<设备>/Blocks/` 下就是全部块的 `.scl` 源码。

---

## 4. 配置（`config.py` + 环境变量）

| 环境变量 | 作用 | 默认值 |
|---|---|---|
| `TIA_PORTAL_DIR` | TIA 安装根目录 | `C:\Program Files\Siemens\Automation\Portal V19` |
| `TIA_OPENNESS_DIR` | Siemens.Engineering.dll 目录 | `<PORTAL>\Bin\PublicAPI` |
| `TIA_PROJECT` | 目标 `.apXX` 工程 | 读 `bridge_target.txt` |
| `TIA_PORT` | 桥 TCP 端口 | `52019` |
| `TIA_WORK` | 工作根目录 | 当前目录 |
| `TIA_SYNC_DIR` | 镜像目录 | `<WORK>/plc_live` |
| `TIA_BASELINE_DIR` | push 基线目录 | `<WORK>/.ide_baseline` |
| `TIA_WS` | plc.py 的工作区 | `<MCP>/test` |
| `TIA_OPENNESS_DIR`（编译/运行时） | 桥找 DLL 的位置 | 同上 |

**换工程 = 改写 `bridge_target.txt` 一行路径 → 桥里 `CLOSE` + `OPEN`，或重启桥。**

---

## 5. 文件清单

| 文件 | 作用 |
|---|---|
| `server.py` | MCP stdio JSON-RPC 主程序，14 个工具 |
| `config.py` | 集中配置（环境变量优先） |
| `doctor.py` | 环境自检，新机器第一步 |
| `bridge_client.py` | 桥的最小客户端 |
| `plc.py` | **统一入口**：status/sync/push/compile/save/cmd，输出 1~5 行 |
| `open_bridge.py` | 编译并分离启动桥（不弹 UAC；`--start-tia` 拉起 TIA；`--open` 打开工程） |
| `sync_state.py` | 工程 → 本地镜像（`--smart` 指纹增量 / `--only` 指定对象） |
| `push_state.py` | 本地镜像 → 工程（自动备份 `_push_backups/`） |
| `push_safe.py` | 安全推送（dirty 检测 + 推送 + 落盘 + 更新基线），**写代码必走** |
| `diff_state.py` | 两份镜像 unified diff 报告 |
| `objstat.py` | STAT 指纹探针（一次往返判断哪些对象变了） |
| `init_workspace.py` | 首次接入初始化（plc_live/.ide_baseline/project.json/AGENTS.md） |
| `test_offline.py` | 离线自测（内置假桥，不需要 TIA） |
| `bridge/` | TiaBridge C# 源码 + csproj + build/launch 脚本 |
| `bridge_target.txt` | 桥启动时自动打开的工程路径（一行） |

---

## 6. 桥协议（127.0.0.1:52019）

一行一个命令，UTF-8，回复以连接关闭为结束。

| 命令 | 说明 |
|---|---|
| `PING` | `PONG <桥pid> TIA <tiaPid>` 或 `PONG <pid> NO_TIA` |
| `ECHO <text>` | 原样返回 |
| `STARTTIA` | 拉起带 UI 的 TIA Portal（已在跑则 attach） |
| `OPEN <apXX>` | 打开工程（自动 OpenWithUpgrade）；已开别的工程报 ERR |
| `CLOSE` | 关闭当前工程（不退出 TIA） |
| `STATUS` | 桥/TIA/工程状态一行 |
| `OBJLIST` | 对象树（2 空格缩进；根=工程名 → `<设备>` → Blocks/Types/Tags） |
| `STAT` | 变更探针：每行 `路径\tkind\t语言\t指纹ticks` |
| `READ <路径>` | `READ ok\nFORMAT scl\|xml\n<文本>` |
| `WRITE <路径> <暂存文件>` | `WRITE ok` / `WRITE created ok`；.scl 走源码导入，.xml 走 Override 导入；目标组自动建 |
| `DELETE <路径>` | 删除对象 |
| `COMPILE [设备]` | `COMPILE ok <错误数> <警告数>` + 明细行 |
| `SAVE` | 工程落盘 |
| `QUIT` | 桥退出（不动 TIA） |

**路径模型**：`<设备名>/Blocks/<组>/<块名>`、`<设备名>/Types/<类型名>`、`<设备名>/Tags/<表名>`。
单 PLC 工程可省略设备段。

---

## 7. 常用工作流

### 7.1 最快路径：`plc.py`（日常只用这一个）

```bash
python plc.py status                        # 镜像 vs 工程（指纹探针）
python plc.py sync                          # 增量拉取（只拉变化的）
python plc.py sync PLC_1/Blocks/FB_Motor    # 只拉指定对象
python plc.py push PLC_1/Blocks/FB_Motor --save   # 检测 → 推送 → 落盘
python plc.py compile                       # 编译，直接给「0 错误, 1 警告」
python plc.py save                          # 工程落盘
python plc.py cmd "OPEN C:\Projects\x.ap19"      # 透传原始桥命令
```

### 7.2 人在 TIA 改，agent 看差异

```bash
python sync_state.py ./plc_baseline        # 1. 冻结基线
#   → 用户在 TIA 里改，改完说一声
python plc.py sync                          # 2. 拉当前态
python diff_state.py ./plc_baseline ./plc_live ./diff_report.md
```

### 7.3 agent 改代码，推回工程

1. 改 `plc_live/<工程>/<设备>/Blocks/**.scl`
2. `python push_safe.py --check --root plc_live [对象]` —— dirty 检测
3. clean → `python push_safe.py --save --root plc_live [对象]`

- dirty（用户在 TIA 改过同一对象）→ **不推**，列 diff 让用户选；
- 每次推送自动备份旧内容到 `_push_backups/<时间戳>/`；
- 推送默认只改工程内存，不 SAVE 不落盘。

### 7.4 新建对象

直接在镜像里写 `.scl`（如 `PLC_1/Blocks/Station/FB_New.scl`），push 即可——
桥 WRITE 对不存在的对象自动创建（`WRITE created ok`），目标组不存在自动建组。

---

## 8. 接入 MCP 客户端

`server.py` 走标准 stdio JSON-RPC：

```json
{
  "mcpServers": {
    "tiaportal": {
      "command": "python",
      "args": ["D:/path/to/tiaportal_mcp/server.py"],
      "env": { "TIA_PORTAL_DIR": "C:\\Program Files\\Siemens\\Automation\\Portal V19" }
    }
  }
}
```

文件层工具不需要桥；`tia_*` 工具需要桥在线（先 `python open_bridge.py --start-tia`）。

---

## 9. TIA Portal 侧踩坑清单（实测/文档确认）

1. **SCL 源码导出**：`ExternalSourceGroup.GenerateSource(blocks, file)`；实例 DB、
   图形块（LAD/FBD/GRAPH）、know-how 保护块导不出源码 → 自动回退 XML。
2. **SCL 源码导入**：`ExternalSources.CreateFromFile(name, file)` +
   `GenerateBlocksFromSource(KeepOnError)`；外部源用完即删，不留痕。
3. **覆盖 = 先删后建**：同名块/类型先 `Delete()` 再导入。
   ⚠ 删 FB 会使其实例 DB 失配（背景 DB 需重新生成），改 FB 接口后注意。
4. **编译**：`PlcSoftware` 不直接实现 `ICompilable`，要 `GetService<ICompilable>().Compile()`
   （底层 CompileProvider 是 internal）。
5. **组类型是兄弟不是父子**：`PlcBlockSystemGroup` 与 `PlcBlockUserGroup` 都继承
   `PlcBlockGroup`，代码里统一用基类声明。
6. **一个 TIA 实例同时只能开一个工程**；OPEN 前先看 STATUS。
7. **attach 要求同位数同权限**：TIA 以管理员跑时，桥也得提权才能 attach。
8. **Openness 无鉴权**：桥只绑 127.0.0.1，不要暴露到局域网。
9. **改 FB 接口不自动更新调用点**：背景 DB / 多重背景在编译时报错属正常。
10. **dotnet 本机 NuGet 可能坏**（`Value cannot be null path1`）：`build_bridge.cmd`
    会自动回退 VS2022 Roslyn csc → Framework 自带 csc，三级保底。

---

## 10. 给 AI agent 的作业守则

1. **先跑 `python doctor.py`**，别凭猜测排查环境；
2. **先 `sync` 再动手**：基于真实代码决策，不靠记忆；
3. **push 前必走 `push_safe.py` dirty 检测**；dirty 时不推，报告用户选；
4. **一次改少量对象**，改完 `READ` 回读核对，再继续；
5. **不替用户 SAVE**，除非明确要求落盘；
6. **不碰在线设备**（本桥不含下载/启停功能，刻意为之）；
7. 用户说"打开 TIA"→ `python open_bridge.py --start-tia`；
8. 用户说"改好了/看看改了啥"→ `sync` + `diff_state.py` 出行级 diff；
9. TIA 是用户的主战场：能不重启就不重启，桥 attach 不锁 UI。

---

## 11. 能力边界

- **图形语言（LAD/FBD/GRAPH）拿不到源码**，只能 XML（可读但编辑体验差）；
- **know-how 保护块**读不出内容（ERR know-how protected）；
- **不含在线功能**：无下载、无启停、无监视表操作——刻意不做，安全；
- **SCL 导入是"删了重建"**：对象 GUID 会变，WinCC/HMI 里按 GUID 的引用需注意
  （按符号名的连接不受影响）；
- 变量表读写走 XML（TIA 没有变量表的源码格式）。

## 12. 版本

- v1.0：14 个 MCP 工具 + 常驻桥 + 双向同步 + 指纹探针 + dirty 保护推送；
  桥在本机 TIA Portal V19 编译通过（net48，框架 csc），协议冒烟测试通过；
  对真实 TIA 工程的读写需首台机器实测后补充踩坑记录。
