# -*- coding: utf-8 -*-
"""diff_state.py — 两份镜像逐对象 unified diff，输出 Markdown 报告。

    python diff_state.py <基线目录> <当前目录> [报告路径]
"""
from __future__ import print_function

import difflib
import io
import os
import sys


def scan(root):
    out = {}
    for dp, _, files in os.walk(root):
        for f in files:
            if os.path.splitext(f)[1] not in (".scl", ".xml"):
                continue
            full = os.path.join(dp, f)
            rel = os.path.relpath(full, root).replace(os.sep, "/")
            try:
                out[rel] = io.open(full, encoding="utf-8-sig").read()
            except Exception:
                pass
    return out


def norm(t):
    return [l.rstrip() for l in t.replace("\r\n", "\n").split("\n")]


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if len(argv) < 2:
        print(__doc__)
        return 2
    a_dir, b_dir = argv[0], argv[1]
    report = argv[2] if len(argv) > 2 else "diff_report.md"
    A, B = scan(a_dir), scan(b_dir)
    only_a = sorted(set(A) - set(B))
    only_b = sorted(set(B) - set(A))
    changed = sorted(p for p in set(A) & set(B) if norm(A[p]) != norm(B[p]))

    lines = ["# 工程差异报告", "",
             "- 基线: `%s`" % os.path.abspath(a_dir),
             "- 当前: `%s`" % os.path.abspath(b_dir),
             "- 变更: %d | 仅当前有(新增): %d | 仅基线有(删除): %d"
             % (len(changed), len(only_b), len(only_a)), ""]
    total_plus = total_minus = 0
    for p in changed:
        diff = list(difflib.unified_diff(norm(A[p]), norm(B[p]),
                                         fromfile="基线/" + p, tofile="当前/" + p, lineterm=""))
        plus = sum(1 for l in diff if l.startswith("+") and not l.startswith("+++"))
        minus = sum(1 for l in diff if l.startswith("-") and not l.startswith("---"))
        total_plus += plus
        total_minus += minus
        lines.append("## %s  (+%d/-%d)" % (p, plus, minus))
        lines.append("```diff")
        lines.extend(diff)
        lines.append("```")
        lines.append("")
    if only_b:
        lines.append("## 新增对象")
        lines += ["- %s" % p for p in only_b] + [""]
    if only_a:
        lines.append("## 已删除对象")
        lines += ["- %s" % p for p in only_a] + [""]

    io.open(report, "w", encoding="utf-8").write("\n".join(lines))
    print("变更 %d 个对象 (+%d/-%d 行), 新增 %d, 删除 %d -> %s"
          % (len(changed), total_plus, total_minus, len(only_b), len(only_a), report))
    for p in changed[:10]:
        print("  ~ %s" % p)
    return 0


if __name__ == "__main__":
    sys.exit(main())
