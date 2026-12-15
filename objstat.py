# -*- coding: utf-8 -*-
"""objstat.py —— 一次往返判断「工程里哪些对象变了」（STAT 指纹探针）。

原理：
TIA 桥提供 STAT 命令直接返回每个对象的修改时间指纹（ModifiedDate ticks），
与本地 stat_fingerprints.json（上次 sync/push 时落盘）比对即可。

用法：
  python objstat.py [--workspace <ws>]     # 摘要 + 变更清单（默认）
  python objstat.py --json                 # 机器可读

退出码：0 = 镜像与工程一致；1 = 有差异；2 = 桥不可用
"""
from __future__ import print_function

import argparse
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import bridge_client as bc
from sync_state import stat_probe, load_fingerprints

DEFAULT_WS = os.environ.get("TIA_WORK") or os.path.join(HERE, "test")


def collect(workspace=DEFAULT_WS):
    """返回 dict：ok / pong / changed / added / missing。changed 含新旧指纹。"""
    mirror = os.path.join(workspace, "plc_live")
    if not os.path.isdir(mirror):
        mirror = workspace                      # 兼容直接指到镜像目录
    fp_new = stat_probe()
    fp_old = load_fingerprints(mirror)
    info = {"ok": True, "pong": bc.ping(), "total": len(fp_new),
            "changed": [], "added": [], "missing": []}
    for p, fp in fp_new.items():
        if p not in fp_old:
            info["added"].append(p)
        elif fp_old[p] != fp:
            info["changed"].append({"path": p, "local": fp_old[p], "ide": fp})
    for p in fp_old:
        if p not in fp_new:
            info["missing"].append(p)           # 本地有、工程里没有（被删了）
    return info


def main(argv=None):
    ap = argparse.ArgumentParser(description="TIA 工程对象变更探针（一次往返）")
    ap.add_argument("--workspace", default=DEFAULT_WS)
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)

    try:
        info = collect(a.workspace)
    except Exception as e:
        if a.json:
            print(json.dumps({"ok": False, "error": str(e)}, ensure_ascii=False))
        else:
            print("ERR 桥不可用或探测失败: %s" % e)
        return 2

    if a.json:
        print(json.dumps(info, ensure_ascii=False, indent=None))
        return 0 if not (info["changed"] or info["added"] or info["missing"]) else 1

    n = len(info["changed"]) + len(info["added"]) + len(info["missing"])
    print("%s | 对象 %d | 变更 %d | 新增 %d | 缺失 %d"
          % (info["pong"], info["total"], len(info["changed"]),
             len(info["added"]), len(info["missing"])))
    for c in info["changed"][:8]:
        print("  ~ %s" % c["path"])
    for p in info["added"][:8]:
        print("  + %s" % p)
    for p in info["missing"][:8]:
        print("  - %s" % p)
    if not n:
        print("镜像与工程一致，无需同步")
    return 0 if not n else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
