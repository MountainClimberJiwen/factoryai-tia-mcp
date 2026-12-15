# -*- coding: utf-8 -*-
"""plc.py —— TIA Portal 统一入口：一条命令干一件事，输出默认 1~5 行。

为什么要它：把常用动作固化，避免每次临时写脚本烧上下文。

子命令：
  status                      工程/镜像一致性（STAT 指纹探针，1 行）
  sync [obj...] [--full]      同步工程 → plc_live（默认增量；带对象名只拉这些）
  push <obj...> [--save]      检测 + 推送（dirty 会拦下；--save 落盘）
  compile [device]            编译 PLC 软件，直接给「N 错误, M 警告」
  save                        工程落盘
  cmd <桥命令>                 透传原始桥命令（兜底，如 cmd "OPEN C:\\Projects\\x.ap19"）

示例：
  python plc.py status
  python plc.py sync PLC_1/Blocks/FB_Motor
  python plc.py push PLC_1/Blocks/FB_Motor --save
  python plc.py compile
"""
from __future__ import print_function

import argparse
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import bridge_client as bc

WS = os.environ.get("TIA_WS") or os.path.join(HERE, "test")
LIVE = os.path.join(WS, "plc_live")


def _call(mod, argv):
    """进程内调用脚本 main(argv)，返回 (rc, 文本)。"""
    import io as _io
    import contextlib
    buf = _io.StringIO() if sys.version_info[0] >= 3 else _io.BytesIO()
    rc = 0
    with contextlib.redirect_stdout(buf):
        try:
            rc = mod.main(argv)
        except SystemExit as e:
            rc = e.code if isinstance(e.code, int) else 1
        except Exception as e:
            rc = 1
            print("ERR %s" % e)
    return (rc or 0), buf.getvalue()


def cmd_status(a):
    import objstat
    try:
        info = objstat.collect(WS)
    except Exception as e:
        print("ERR 桥不可用或探测失败: %s" % e)
        return 2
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


def cmd_sync(a):
    import sync_state
    argv = [LIVE]
    objs = getattr(a, "objects", None) or []
    if objs:
        argv.extend(["--only"] + objs)
    elif not a.full:
        argv.append("--smart")
    rc, txt = _call(sync_state, argv)
    out = [l for l in txt.splitlines() if l.strip()]
    print("\n".join(out[-4:]))
    return rc


def cmd_push(a):
    import push_safe
    common = ["--root", LIVE]
    rc, out = _call(push_safe, ["--check", "--quiet"] + common + a.objects)
    if rc != 0:
        print(out.strip()[-500:])
        print("未推送。先 sync 拉取工程改动，或确认后手工覆盖。")
        return 1
    argv = (["--save"] if a.save else []) + common + a.objects
    rc2, out2 = _call(push_safe, argv)
    keep = ("✓", "+", "⚠", "ERR", "完成", "基线已更新", "失败", "SAVE")
    tail = [l for l in out2.splitlines() if l.strip() and l.strip().startswith(keep)]
    print("\n".join(tail[-4:]) or "push 完成")
    return rc2


def cmd_compile(a):
    try:
        rep = bc.cmd("COMPILE" + ((" " + a.device) if a.device else ""), timeout=600)
    except Exception as e:
        print("ERR 桥不可用: %s" % e)
        return 2
    lines = rep.split("\n")
    head = lines[0]
    if not head.startswith("COMPILE ok"):
        print(head[:200])
        return 1
    _, _, errs, warns = head.split()[:4]
    print("编译: %s 错误, %s 警告" % (errs, warns))
    for l in lines[1:14]:
        print("  " + l[:180])
    if len(lines) > 14:
        print("  ... 其余 %d 行省略" % (len(lines) - 14))
    return 0 if errs == "0" else 1


def cmd_save(a):
    try:
        print(bc.cmd("SAVE", timeout=300))
        return 0
    except Exception as e:
        print("ERR %s" % e)
        return 2


def cmd_cmd(a):
    try:
        print(bc.cmd(" ".join(a.raw), timeout=120)[:800])
        return 0
    except Exception as e:
        print("ERR %s" % e)
        return 2


def main():
    ap = argparse.ArgumentParser(description="TIA Portal 统一入口（精简输出）")
    sub = ap.add_subparsers(dest="cmd")

    sub.add_parser("status").set_defaults(fn=cmd_status)
    p_sync = sub.add_parser("sync")
    p_sync.add_argument("objects", nargs="*", help="只同步这些对象（跳过全量遍历）")
    p_sync.add_argument("--full", action="store_true")
    p_sync.set_defaults(fn=cmd_sync)
    p_push = sub.add_parser("push")
    p_push.add_argument("objects", nargs="+")
    p_push.add_argument("--save", action="store_true")
    p_push.set_defaults(fn=cmd_push)
    p_comp = sub.add_parser("compile")
    p_comp.add_argument("device", nargs="?", default=None)
    p_comp.set_defaults(fn=cmd_compile)
    sub.add_parser("save").set_defaults(fn=cmd_save)
    p_raw = sub.add_parser("cmd", help="透传原始桥命令")
    p_raw.add_argument("raw", nargs="+")
    p_raw.set_defaults(fn=cmd_cmd)

    a = ap.parse_args()
    if not getattr(a, "fn", None):
        ap.print_help()
        return 0
    return a.fn(a) or 0


if __name__ == "__main__":
    sys.exit(main())
