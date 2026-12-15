# -*- coding: utf-8 -*-
"""
sync_state.py — 从 TiaBridge 同步 TIA Portal 工程「内部代码状态」到本地镜像树。

产出：
  <out>/<工程名>/<设备>/Blocks/**.scl|xml   逐对象源码（SCL 优先，图形块为 XML）
  <out>/<工程名>/<设备>/Types/**.scl|xml    PLC 数据类型
  <out>/<工程名>/<设备>/Tags/**.xml         变量表
  <out>/stat_fingerprints.json              对象指纹（STAT 探针用）
  <out>/state_report.md                     同步报告

用法: python sync_state.py [--fast|--smart] [--only 对象...] [输出目录]
      --smart 增量模式（推荐）：先用 STAT 指纹探针算出变更，只 READ 变了的对象
      --fast  跳过本地已存在的对象（前提是镜像最新）
      --only  只同步指定对象（如 PLC_1/Blocks/FB_Motor 或 FB_Motor）
"""
import io
import json
import os
import re
import sys
import time
import argparse

import bridge_client as bc
import config

DEFAULT_OUT = config.SYNC_DIR
FINGERPRINTS = "stat_fingerprints.json"


def parse_tree(text):
    """OBJLIST 回复 -> (根名, [(depth, name)])，深度已相对根归一。"""
    lines = text.split("\n")
    if not lines or not lines[0].startswith("OBJLIST"):
        raise RuntimeError("unexpected reply: %r" % text[:200])
    items = []
    for line in lines[1:]:
        if not line.strip():
            continue
        stripped = line.lstrip(" ")
        depth = (len(line) - len(stripped)) // 2
        items.append((depth, stripped))
    root = ""
    if items and items[0][0] == 0:
        root = items[0][1]
        items = [(max(0, d - 1), n) for d, n in items[1:]]
    return root, items


def tree_paths(items):
    """[(depth, name)] -> [相对路径]，同时返回叶子集合。"""
    paths = []
    stack = []
    for depth, name in items:
        stack = stack[:depth]
        paths.append("/".join(stack + [name]))
        stack = stack + [name]
    leaves = set()
    for i, (d, n) in enumerate(items):
        if i + 1 == len(items) or items[i + 1][0] <= d:
            leaves.add(paths[i])
    return paths, leaves


def safe_name(n):
    return re.sub(r'[<>:"/\\|?*]', "_", n).strip() or "_"


def read_object(path, timeout=60):
    """桥 READ -> (format, text) 或 (None, 错误文本)。"""
    rep = bc.cmd("READ " + path, timeout=timeout)
    if not rep.startswith("READ ok"):
        return None, rep
    body = rep[len("READ ok\n"):]
    fmt = "scl"
    if body.startswith("FORMAT "):
        head, _, body = body.partition("\n")
        fmt = head[len("FORMAT "):].strip() or "scl"
    return fmt, body


def load_fingerprints(out):
    p = os.path.join(out, FINGERPRINTS)
    if os.path.exists(p):
        try:
            return json.loads(io.open(p, encoding="utf-8").read())
        except Exception:
            pass
    return {}


def save_fingerprints(out, fp):
    os.makedirs(out, exist_ok=True)
    io.open(os.path.join(out, FINGERPRINTS), "w", encoding="utf-8").write(
        json.dumps(fp, ensure_ascii=False, indent=0, sort_keys=True))


def stat_probe():
    """STAT 回复 -> {path: fingerprint}。含 kind/lang 的行才算对象。"""
    rep = bc.cmd("STAT", timeout=120)
    if not rep.startswith("STAT ok"):
        raise RuntimeError("STAT failed: %s" % rep[:200])
    out = {}
    for line in rep.split("\n")[1:]:
        parts = line.split("\t")
        if len(parts) >= 4:
            out[parts[0]] = parts[3]
    return out


def local_path(out, root, path, fmt):
    return os.path.join(out, safe_name(root) if root else "",
                        *[safe_name(x) for x in path.split("/")]) + "." + fmt


def find_local(out, root, path):
    for fmt in ("scl", "xml"):
        p = local_path(out, root, path, fmt)
        if os.path.isfile(p):
            return p
    return None


def main(argv=None):
    ap = argparse.ArgumentParser(description="从桥同步 TIA 工程内部代码状态到本地镜像")
    ap.add_argument("out", nargs="?", default=DEFAULT_OUT)
    ap.add_argument("--fast", action="store_true", help="增量：跳过本地已存在对象")
    ap.add_argument("--smart", action="store_true", help="增量：只同步指纹变更/新增的对象（推荐）")
    ap.add_argument("--only", nargs="*", default=None, help="只同步指定对象")
    a = ap.parse_args(argv)
    out = a.out
    t0 = time.time()
    print("PING ->", bc.ping())
    root, items = parse_tree(bc.cmd("OBJLIST", timeout=120))
    paths, leaves = tree_paths(items)
    print("工程: %s | 节点: %d | 叶子对象: %d" % (root, len(paths), len(leaves)))

    only = set((x or "").strip("/") for x in (a.only or []) if (x or "").strip())
    fp_new = {}
    want = set(leaves)
    fast_skipped = 0

    if a.smart and not only:
        try:
            fp_new = stat_probe()
            fp_old = load_fingerprints(out)
            changed = set(p for p in leaves if p in fp_new and fp_old.get(p) != fp_new[p])
            # 指纹没变且本地文件在 → 跳过
            stale = set(p for p in leaves
                        if fp_old.get(p) == fp_new.get(p) and find_local(out, root, p))
            want = (changed | (set(leaves) - set(fp_old))) - stale
            fast_skipped = len(stale)
            print("探针: 变更/新增 %d → 只同步这些，跳过 %d" % (len(want), len(stale)))
        except Exception as e:
            print("WARN 探针不可用(%s)，回退全量同步" % e)

    written, skipped = [], []
    for path in sorted(leaves):
        if only and not (path in only or path.split("/")[-1] in only):
            continue
        if path not in want and not only:
            continue
        if a.fast and find_local(out, root, path):
            fast_skipped += 1
            continue
        fmt, text_or_err = read_object(path)
        if fmt is None:
            skipped.append((path, text_or_err[:80]))
            continue
        full = local_path(out, root, path, fmt)
        os.makedirs(os.path.dirname(full), exist_ok=True)
        io.open(full, "w", encoding="utf-8", newline="\n").write(text_or_err)
        written.append((path, fmt, len(text_or_err)))

    # 指纹落盘（全量/智能同步后都刷新；--only 时合并旧值）
    if not fp_new:
        try:
            fp_new = stat_probe()
        except Exception:
            fp_new = {}
    if fp_new:
        if only:
            merged = load_fingerprints(out)
            merged.update(fp_new)
            fp_new = merged
        save_fingerprints(out, fp_new)

    dt = time.time() - t0
    os.makedirs(out, exist_ok=True)
    rep_path = os.path.join(out, "state_report.md")
    lines = [
        "# TIA Portal 工程状态同步报告", "",
        "- 同步时间: %s" % time.strftime("%Y-%m-%d %H:%M:%S"),
        "- 来源: TiaBridge（127.0.0.1:%d），反映**内存中当前状态**" % config.PORT,
        "- 工程: %s | 叶子对象: %d / 导出: %d / 跳过: %d / 指纹跳过: %d / 耗时: %.1fs"
        % (root, len(leaves), len(written), len(skipped), fast_skipped, dt),
        "", "## 导出对象", "", "| 路径 | 格式 | 字符数 |", "|---|---|---|",
    ]
    for p, f, n in written:
        lines.append("| %s | %s | %d |" % (p, f, n))
    if skipped:
        lines += ["", "## 跳过", ""]
        lines += ["- %s — %s" % (p, r) for p, r in skipped]
    io.open(rep_path, "w", encoding="utf-8").write("\n".join(lines) + "\n")

    print("已导出 %d 个对象，跳过 %d%s → %s"
          % (len(written), len(skipped),
             ("，指纹/存在跳过 %d" % fast_skipped) if fast_skipped else "", out))
    for p, f, n in written[:8]:
        print("  %-60s %-4s %6d" % (p, f, n))
    if len(written) > 8:
        print("  ... 其余 %d 个见 %s" % (len(written) - 8, rep_path))
    return 0


if __name__ == "__main__":
    sys.exit(main())
