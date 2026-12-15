# -*- coding: utf-8 -*-
"""init_workspace.py — 首次接入一个 TIA Portal 工程时的初始化。

    python init_workspace.py [--workspace <dir>]

产出（在 <workspace> 下，默认 <MCP目录>/test）：
  plc_live/        工程镜像（sync 的目标，push 的源）
  .ide_baseline/   push 安全检测基线
  project.json     工程档案（桥目标工程路径、接入时间）
  AGENTS.md        agent 工作约定入口

如果桥在线且工程已打开，会顺带跑一次 sync_state 拉取初始镜像。
"""
from __future__ import print_function

import io
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import config
import bridge_client as bc

AGENTS_MD = u"""# AGENTS.md — TIA Portal 工程 agent 工作约定

本工作区由 `tiaportal_mcp/init_workspace.py` 建立。读写工程前必读。

## 目录

| 目录 | 用途 |
|---|---|
| `plc_live/` | 工程镜像（`<工程名>/<设备>/Blocks|Types|Tags/**.scl|.xml`），agent 读写的源 |
| `.ide_baseline/` | push 安全基线（上次操作后工程已知状态） |
| `plc_baseline/` | 可选长期快照（diff 基准） |

## 铁律

1. 读写工程一律走 TiaBridge（`bridge_client.py` / `plc.py`），不手改 `.apXX` 文件。
2. push 前必走 `push_safe.py` dirty 检测；dirty（用户在 TIA 里改过）时不推，先报告。
3. 推送默认不落盘；用户说"保存"才 `--save`。
4. 不下载、不启停真实 PLC——Openness 桥只管工程，不碰在线设备。
5. 大范围改动前先备份工程文件（`.apXX` 整个目录复制）。

## 常用命令（在 tiaportal_mcp 目录下）

```bash
python plc.py status            # 镜像 vs 工程一致性（指纹探针）
python plc.py sync              # 增量拉取
python plc.py sync <对象>       # 只拉指定对象
python plc.py push <对象> --save
python plc.py compile           # 编译，直接给错误/警告
```
"""


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    ws = os.path.join(HERE, "test")
    if "--workspace" in argv:
        ws = argv[argv.index("--workspace") + 1]
    ws = os.path.abspath(ws)

    os.makedirs(os.path.join(ws, "plc_live"), exist_ok=True)
    os.makedirs(os.path.join(ws, ".ide_baseline"), exist_ok=True)

    info = {
        "created": time.strftime("%Y-%m-%d %H:%M:%S"),
        "mcp_dir": HERE,
        "bridge_target": config.project_path(),
        "port": config.PORT,
    }
    with io.open(os.path.join(ws, "project.json"), "w", encoding="utf-8") as f:
        f.write(json.dumps(info, ensure_ascii=False, indent=2))
    with io.open(os.path.join(ws, "AGENTS.md"), "w", encoding="utf-8") as f:
        f.write(AGENTS_MD)
    print("工作区已初始化: %s" % ws)
    print("  plc_live/  .ide_baseline/  project.json  AGENTS.md")

    # 桥在线就顺手拉一次初始镜像
    try:
        pong = bc.ping()
        print("桥在线: %s" % pong)
        if "NO_TIA" not in pong:
            import sync_state
            print("拉取初始镜像 ...")
            sync_state.main([os.path.join(ws, "plc_live")])
        else:
            print("（TIA 未启动，跳过初始同步；open_bridge.py --start-tia 后再 sync）")
    except Exception:
        print("（桥未启动，跳过初始同步；先 python open_bridge.py）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
