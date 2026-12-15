# -*- coding: utf-8 -*-
"""push_safe.py — 安全推送: push 前检测工程是否被用户改过(相对 .ide_baseline 基线)。

原理:
  基线 .ide_baseline/ 记录「上次操作后工程的已知状态」。
  push 前对比工程当前(READ 全文) vs 基线:
    - 当前 == 基线 → 工程没被动过 → 安全推
    - 当前 != 基线 → 被用户改过 → 报 diff + 不推 + 让用户选择

用法:
  python push_safe.py --init-baseline [--root DIR] [对象 ...]   # 用当前工程状态建基线
  python push_safe.py [--root DIR] [--save] [--quiet] [对象 ...] # 检测 → clean 才推
  python push_safe.py --check [--root DIR] [对象 ...]            # 只检测不推
"""
from __future__ import print_function

import difflib
import io
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import bridge_client as bc
import config
from sync_state import read_object, find_local, parse_tree, tree_paths, local_path
from push_state import collect, obj_path

WORK = os.environ.get("TIA_WORK") or os.getcwd()
DEFAULT_ROOT = os.path.join(WORK, "plc_live")
BASELINE = config.BASELINE_DIR


def norm(t):
    t = t.replace("\r\n", "\n").replace("\r", "\n")
    lines = [l.rstrip() for l in t.split("\n")]
    while lines and not lines[0]:
        lines.pop(0)
    while lines and not lines[-1]:
        lines.pop()
    return lines


def read_text(p):
    with io.open(p, "r", encoding="utf-8-sig") as f:
        return f.read()


def baseline_file(path):
    return os.path.join(BASELINE, path.replace("/", os.sep) + ".scl")


def parse_argv(argv):
    flags = {"dry": "--dry-run" in argv, "save": "--save" in argv,
             "check": "--check" in argv, "init": "--init-baseline" in argv,
             "quiet": "--quiet" in argv}
    diff_lines = 25
    if "--diff-lines" in argv:
        try:
            diff_lines = int(argv[argv.index("--diff-lines") + 1])
        except (IndexError, ValueError):
            pass
    root = DEFAULT_ROOT
    if "--root" in argv:
        root = argv[argv.index("--root") + 1]
    skip = False
    targets = []
    for a in argv:
        if skip:
            skip = False
            continue
        if a in ("--root", "--diff-lines"):
            skip = True
            continue
        if a.startswith("--"):
            continue
        targets.append(a)
    return flags, root, targets, diff_lines


def mirror_root_name(root):
    """镜像根下第一层目录名 = 工程名（sync 落盘结构）。"""
    try:
        subs = [d for d in os.listdir(root) if os.path.isdir(os.path.join(root, d))
                and not d.startswith("_") and not d.startswith(".")]
        return subs[0] if subs else ""
    except Exception:
        return ""


def main(argv):
    flags, root, targets, diff_lines = parse_argv(argv)
    if not os.path.isdir(root):
        print("ERR 镜像目录不存在: %s" % root)
        return 3
    try:
        print("PING ->", bc.ping())
    except Exception as e:
        print("ERR 桥不可用: %s" % e)
        return 4

    files = collect(root, targets)
    paths = [obj_path(root, f) for f in files]
    print("对象: %d  基线: %s  [%s]" % (len(paths), BASELINE,
          "INIT" if flags["init"] else "CHECK" if flags["check"] else "PUSH"))

    if flags["init"]:
        n = 0
        for p in paths:
            fmt, txt = read_object(p)
            if fmt is None:
                print("  [SKIP] %s — %s" % (p, txt[:60]))
                continue
            bf = baseline_file(p)
            os.makedirs(os.path.dirname(bf), exist_ok=True)
            io.open(bf, "w", encoding="utf-8", newline="\n").write(txt)
            n += 1
        print("基线已初始化: %d 个对象 -> %s" % (n, BASELINE))
        return 0

    dirty, clean = [], []
    for p in paths:
        fmt, txt = read_object(p)
        if fmt is None:
            if "not found" in txt:
                clean.append(p)                 # 新对象，无覆盖风险
                print("  [NEW] %s — 工程不存在, 将创建" % p)
            else:
                print("  [SKIP] %s — %s" % (p, txt[:60]))
            continue
        bf = baseline_file(p)
        if os.path.exists(bf):
            base = read_text(bf)
            if norm(txt) != norm(base):
                dirty.append((p, base, txt))
            else:
                clean.append(p)
        else:
            clean.append(p)
            print("  [FIRST] %s — 无基线, 视为 clean" % p)

    if dirty:
        if flags["quiet"]:
            print("⚠ DIRTY %d: %s" % (len(dirty), ", ".join(p for p, _, _ in dirty)))
            print("(--quiet 模式未展开 diff；去掉 --quiet 看差异)")
            return 1
        print("\n=== ⚠ DIRTY: 工程被改过(相对基线), push 会覆盖以下改动 ===")
        for p, base, ide in dirty:
            print("\n[%s]" % p)
            diff = list(difflib.unified_diff(
                norm(base), norm(ide), fromfile="基线(上次已知)", tofile="工程当前", lineterm=""))
            for l in diff[:diff_lines]:
                print("  " + l)
            if len(diff) > diff_lines:
                print("  ... (共 %d 行 diff)" % len(diff))
        print("\n⚠ %d 个对象工程端有未同步改动, push 会覆盖。" % len(dirty))
        print("请选择: (1)直接覆盖丢弃工程改动 (2)先 sync 把工程改动拉下来再改")
        print("(本脚本未推送)")
        return 1

    print("\n✓ %d 个对象 clean, 可安全推送" % len(clean))
    if flags["check"] or flags["dry"]:
        print("[仅检测/dry-run] 不推送")
        return 0

    args = [sys.executable, os.path.join(HERE, "push_state.py"), "--root", root]
    if flags["save"]:
        args.append("--save")
    args.extend(clean)
    rc = subprocess.call(args, cwd=HERE)
    if rc != 0:
        print("push_state.py 失败 rc=%d" % rc)
        return rc

    if flags["save"] and clean:
        n = 0
        for p in clean:
            fmt, txt = read_object(p)
            if fmt is None:
                continue
            bf = baseline_file(p)
            os.makedirs(os.path.dirname(bf), exist_ok=True)
            io.open(bf, "w", encoding="utf-8", newline="\n").write(txt)
            n += 1
        print("基线已更新: %d 个对象" % n)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
