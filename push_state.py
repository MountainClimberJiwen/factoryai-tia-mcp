# -*- coding: utf-8 -*-
"""push_state.py — 本地镜像 → TIA 工程（经桥 WRITE，默认 dry-run + 自动备份）。

镜像文件约定（sync_state.py 产出）：
  <root>/<工程名>/<设备>/Blocks/**.scl|.xml
  桥路径 = 去掉根目录与扩展名，如 PLC_1/Blocks/Station/FB_Motor

    python push_state.py [--root DIR] [--dry-run] [--save] [对象 ...]
      --dry-run  只列出会推的对象，不写（默认不带参数时也是 dry 风格：不 SAVE）
      --save     推完落盘（project.Save()）
      对象       相对 root 的路径（可省略扩展名）；不给 = 全部

安全纪律：推送只改工程内存，不 --save 不落盘；
每个对象推送前把旧内容备份到 <root>/_push_backups/<时间戳>/。
"""
from __future__ import print_function

import io
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import bridge_client as bc
from sync_state import read_object

WORK = os.environ.get("TIA_WORK") or os.getcwd()
DEFAULT_ROOT = os.path.join(WORK, "plc_live")


def collect(root, targets):
    files = []

    def resolve(t):
        """目标可省略工程名前缀：先试 <root>/<t>，再试 <root>/*/<t>。"""
        p = t if os.path.isabs(t) else os.path.join(root, t.replace("/", os.sep))
        candidates = [p]
        if not os.path.isabs(t):
            import glob
            candidates.extend(glob.glob(os.path.join(root, "*", t.replace("/", os.sep))))
        for c in candidates:
            hit = None
            if os.path.isdir(c):
                return c
            if os.path.splitext(c)[1] in (".scl", ".xml") and os.path.isfile(c):
                return c
            for ext in (".scl", ".xml"):
                if os.path.isfile(c + ext):
                    return c + ext
        return None

    if targets:
        for t in targets:
            p = resolve(t)
            if p is None:
                continue
            if os.path.isdir(p):
                for dp, _, fn in os.walk(p):
                    for f in fn:
                        if os.path.splitext(f)[1] in (".scl", ".xml"):
                            files.append(os.path.join(dp, f))
            else:
                files.append(p)
    else:
        for dp, _, fn in os.walk(root):
            for f in fn:
                if os.path.splitext(f)[1] in (".scl", ".xml") and "_push_backups" not in dp:
                    files.append(os.path.join(dp, f))
    return sorted(set(files))


def obj_path(root, full):
    rel = os.path.relpath(full, root).replace(os.sep, "/")
    segs = rel.split("/")
    # 去掉镜像根（工程名）段：PLC_1/Blocks/... 才是桥路径
    if len(segs) > 1:
        segs = segs[1:]
    rel = "/".join(segs)
    return os.path.splitext(rel)[0]


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    dry = "--dry-run" in argv
    save = "--save" in argv
    root = DEFAULT_ROOT
    if "--root" in argv:
        root = argv[argv.index("--root") + 1]
    targets = [x for x in argv if not x.startswith("--") and x != root]

    if not os.path.isdir(root):
        print("ERR 镜像目录不存在: %s" % root)
        return 3
    try:
        print("PING ->", bc.ping())
    except Exception as e:
        print("ERR 桥不可用: %s" % e)
        return 4

    files = collect(root, targets)
    print("对象: %d  根: %s  [%s]" % (len(files), root,
          "DRY-RUN" if dry else "PUSH" + ("+SAVE" if save else "")))

    if dry:
        for f in files:
            print("  将推送: %s" % obj_path(root, f))
        print("(dry-run，未改动工程)")
        return 0

    ts = time.strftime("%Y%m%d_%H%M%S")
    ok, created, failed = 0, 0, 0
    for f in files:
        path = obj_path(root, f)
        # 备份旧内容
        fmt, old = read_object(path)
        if fmt:
            bdir = os.path.join(root, "_push_backups", ts)
            bfile = os.path.join(bdir, path.replace("/", os.sep) + "." + fmt)
            os.makedirs(os.path.dirname(bfile), exist_ok=True)
            io.open(bfile, "w", encoding="utf-8", newline="\n").write(old)
        rep = bc.cmd("WRITE %s %s" % (path, os.path.abspath(f)), timeout=120)
        if rep.startswith("WRITE created"):
            created += 1
            print("  + %s (新建)" % path)
        elif rep.startswith("WRITE ok"):
            ok += 1
            print("  ✓ %s" % path)
        else:
            failed += 1
            print("  ✗ %s — %s" % (path, rep[:120]))
    if save and not failed:
        print("SAVE ->", bc.cmd("SAVE", timeout=300))
    elif save:
        print("有失败对象，跳过 SAVE")
    print("完成: 覆盖 %d / 新建 %d / 失败 %d" % (ok, created, failed))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
