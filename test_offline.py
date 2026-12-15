# -*- coding: utf-8 -*-
"""test_offline.py — 离线自测（不需要 TIA / 桥进程）。

起一个内存假桥（实现 PING/ECHO/OBJLIST/READ/WRITE/STAT/SAVE），
验证：协议握手、sync_state 导出镜像、指纹探针、push_state 写回。

    python test_offline.py
"""
from __future__ import print_function

import io
import os
import shutil
import socket
import sys
import tempfile
import threading

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import config

FAILURES = []


def check(name, cond, detail=""):
    mark = "[ OK ]" if cond else "[FAIL]"
    print("%s %s%s" % (mark, name, (" — " + detail) if detail and not cond else ""))
    if not cond:
        FAILURES.append(name)


# ---------------- 假桥 ----------------

MOCK_OBJECTS = {
    "PLC_1/Blocks/Main": ("scl", u'ORGANIZATION_BLOCK "Main"\nBEGIN\n  // hello\nEND_ORGANIZATION_BLOCK\n'),
    "PLC_1/Blocks/Station/FB_Motor": ("scl", u'FUNCTION_BLOCK "FB_Motor"\nBEGIN\nEND_FUNCTION_BLOCK\n'),
    "PLC_1/Types/UT_Axis": ("scl", u'TYPE "UT_Axis"\nSTRUCT\n  Pos : REAL;\nEND_STRUCT;\nEND_TYPE\n'),
    "PLC_1/Tags/DefaultTagTable": ("xml", u'<?xml version="1.0"?><Document></Document>\n'),
}


def mock_bridge(port, ready):
    srv = socket.socket()
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind(("127.0.0.1", port))
    srv.listen(5)
    ready.set()
    while True:
        try:
            conn, _ = srv.accept()
        except Exception:
            return
        try:
            buf = b""
            while not buf.endswith(b"\n"):
                d = conn.recv(65536)
                if not d:
                    break
                buf += d
            line = buf.decode("utf-8", "replace").strip()
            verb, _, rest = line.partition(" ")
            if verb == "PING":
                rep = "PONG 99999 TIA 1234"
            elif verb == "ECHO":
                rep = rest
            elif verb == "OBJLIST":
                rep = ("OBJLIST ok\nTestProject\n  PLC_1\n    Blocks\n      Main\n"
                       "      Station\n        FB_Motor\n    Types\n      UT_Axis\n"
                       "    Tags\n      DefaultTagTable")
            elif verb == "STAT":
                rows = ["STAT ok"]
                for p in MOCK_OBJECTS:
                    rows.append("%s\tFB\tSCL\t1000" % p)
                rep = "\n".join(rows)
            elif verb == "READ":
                obj = MOCK_OBJECTS.get(rest)
                rep = ("READ ok\nFORMAT %s\n%s" % obj) if obj else "ERR not found: " + rest
            elif verb == "WRITE":
                path, _, stage = rest.rpartition(" ")
                text = io.open(stage, encoding="utf-8").read()
                existed = path in MOCK_OBJECTS
                MOCK_OBJECTS[path] = ("xml" if stage.endswith(".xml") else "scl", text)
                rep = "WRITE ok" if existed else "WRITE created ok"
            elif verb == "SAVE":
                rep = "OK saved"
            elif verb == "COMPILE":
                rep = "COMPILE ok 0 0\n== PLC_1 state=Success errors=0 warnings=0"
            else:
                rep = "ERR unknown command: " + verb
            conn.sendall(rep.encode("utf-8"))
        finally:
            conn.close()


def main():
    port = 52999
    os.environ["TIA_PORT"] = str(port)
    config.PORT = port
    import bridge_client as bc
    bc.PORT = port

    ready = threading.Event()
    t = threading.Thread(target=mock_bridge, args=(port, ready))
    t.daemon = True
    t.start()
    ready.wait(5)

    print("== 协议握手 ==")
    check("PING", bc.ping() == "PONG 99999 TIA 1234")
    check("ECHO", bc.cmd("ECHO hello") == "hello")

    tmp = tempfile.mkdtemp(prefix="tia_test_")
    try:
        print("== sync_state ==")
        import sync_state
        rc = sync_state.main([tmp])
        check("sync rc", rc == 0)
        main_scl = os.path.join(tmp, "TestProject", "PLC_1", "Blocks", "Main.scl")
        check("Main.scl 落盘", os.path.isfile(main_scl))
        fb = os.path.join(tmp, "TestProject", "PLC_1", "Blocks", "Station", "FB_Motor.scl")
        check("FB_Motor.scl 落盘（带子组）", os.path.isfile(fb))
        check("指纹落盘", os.path.isfile(os.path.join(tmp, "stat_fingerprints.json")))
        if os.path.isfile(main_scl):
            body = io.open(main_scl, encoding="utf-8").read()
            check("内容为 SCL 源码", "ORGANIZATION_BLOCK" in body)

        print("== objstat ==")
        import objstat
        info = objstat.collect(tmp)
        check("探针无差异", not (info["changed"] or info["added"] or info["missing"]))

        print("== push_state ==")
        io.open(main_scl, "w", encoding="utf-8").write(
            u'ORGANIZATION_BLOCK "Main"\nBEGIN\n  // changed\nEND_ORGANIZATION_BLOCK\n')
        import push_state
        rc = push_state.main(["--root", tmp, "--save", "PLC_1/Blocks/Main.scl"])
        check("push rc", rc == 0)
        check("工程端已更新", "// changed" in MOCK_OBJECTS["PLC_1/Blocks/Main"][1])
        check("备份生成", os.path.isdir(os.path.join(tmp, "_push_backups")))

        print("== push 新对象 ==")
        newf = os.path.join(tmp, "TestProject", "PLC_1", "Blocks", "FB_New.scl")
        io.open(newf, "w", encoding="utf-8").write(
            u'FUNCTION_BLOCK "FB_New"\nBEGIN\nEND_FUNCTION_BLOCK\n')
        rc = push_state.main(["--root", tmp, "PLC_1/Blocks/FB_New.scl"])
        check("新对象创建", "PLC_1/Blocks/FB_New" in MOCK_OBJECTS)

        print("== server 工具注册 ==")
        import server
        check("工具数 >= 12", len(server.TOOLS) >= 12, str(len(server.TOOLS)))
        check("tia_read_object 走桥",
              "ORGANIZATION_BLOCK" in server.t_tia_read_object("PLC_1/Blocks/Main"))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    print()
    if FAILURES:
        print("失败 %d 项: %s" % (len(FAILURES), ", ".join(FAILURES)))
        return 1
    print("离线自测全部通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
