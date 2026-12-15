# AGENTS.md — tiaportal_mcp 包级 agent 约定

> 你是通过 `tiaportal_mcp` 读写西门子 TIA Portal 工程的 agent。本文件是入口约定。

## 工作区

默认工作区：`<本目录>/test/`（可用环境变量 `TIA_WS` 换）。

| 位置 | 用途 |
|---|---|
| `<ws>/plc_live/<工程>/<设备>/Blocks|Types|Tags/**` | 工程镜像（`.scl` / `.xml`），读写的源 |
| `<ws>/.ide_baseline/` | push 安全基线 |
| `<ws>/plc_baseline/` | 长期快照（diff 基准） |
| `bridge_target.txt` | 桥启动时自动打开的工程（唯一事实来源） |

## 最小工作流

1. `python doctor.py` —— 环境自检
2. `python open_bridge.py --start-tia` —— 桥 + TIA + 工程就绪
3. `python plc.py sync` —— 拉镜像
4. 改 `plc_live/**/*.scl`
5. `python plc.py push <对象> --save` —— dirty 检测通过才推
6. `python plc.py compile` —— 看「N 错误, M 警告」

## 铁律

- push 必走 `push_safe.py`（dirty 检测），禁止直接 `push_state.py` 覆盖
- 推送默认不落盘；用户说保存才 `--save`
- 不下载、不启停真实 PLC（本桥刻意无在线功能）
- 大范围改动前备份工程目录（整个 `.apXX` 所在目录）
- 桥日志：`bridge/tia_bridge.log`（每条命令都有记录）
