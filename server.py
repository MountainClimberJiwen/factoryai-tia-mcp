# -*- coding: utf-8 -*-
"""server.py — TIA Portal MCP stdio 服务器（JSON-RPC over stdio，每行一个 JSON）。

把 TiaBridge 的工程读写能力封装成 MCP 工具。零第三方依赖。

工具清单：
  文件层（不需要桥/TIA）：
    read_text_file / write_text_file / list_directory / backup_project
  桥层（需要桥在线 + 工程打开）：
    tia_status        桥/TIA/工程状态
    tia_list_objects  对象树（OBJLIST）
    tia_read_object   读单个对象（SCL 源码或 XML）
    tia_write_object  写/建对象（content 直接给文本，自动判 SCL/XML）
    tia_delete_object 删除对象
    tia_compile       编译 PLC 软件，返回错误/警告
    tia_save          工程落盘
    tia_open_project  打开工程
    tia_sync          工程 → 本地镜像（可选指定对象）
    tia_push          本地镜像 → 工程（默认 dirty 检测保护）
"""
import io
import json
import os
import shutil
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import config
import bridge_client as bc

# ---------------- 工具实现 ----------------

def t_read_text_file(path):
    with io.open(path, "r", encoding="utf-8-sig") as f:
        return f.read()


def t_write_text_file(path, content):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with io.open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(content)
    return "written %d chars -> %s" % (len(content), path)


def t_list_directory(path):
    return "\n".join(sorted(os.listdir(path)))


def t_backup_project(project_path, backup_dir):
    os.makedirs(backup_dir, exist_ok=True)
    ts = time.strftime("%Y%m%d_%H%M%S")
    base = os.path.basename(project_path)
    dst = os.path.join(backup_dir, "%s.%s.bak" % (base, ts))
    shutil.copy2(project_path, dst)
    return "backup -> %s" % dst


def t_tia_status():
    pong = bc.ping()
    status = bc.cmd("STATUS")
    return "%s\n%s" % (pong, status)


def t_tia_list_objects():
    return bc.cmd("OBJLIST", timeout=120)


def t_tia_read_object(path):
    return bc.cmd("READ " + path, timeout=120)


def t_tia_write_object(path, content):
    """写对象：content 是 SCL 源码或导出 XML（以 < 开头自动判 XML）。"""
    ext = ".xml" if content.lstrip().startswith("<") else ".scl"
    fd, tmp = tempfile.mkstemp(prefix="tia_write_", suffix=ext)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(content.replace("\r\n", "\n").encode("utf-8"))
        return bc.cmd("WRITE %s %s" % (path, tmp), timeout=180)
    finally:
        try:
            os.remove(tmp)
        except Exception:
            pass


def t_tia_delete_object(path):
    return bc.cmd("DELETE " + path, timeout=60)


def t_tia_compile(device=None):
    return bc.cmd("COMPILE" + ((" " + device) if device else ""), timeout=600)


def t_tia_save():
    return bc.cmd("SAVE", timeout=300)


def t_tia_open_project(path):
    return bc.cmd("OPEN " + path, timeout=600)


def t_tia_sync(objects=None, out_dir=None):
    import sync_state
    argv = [out_dir or config.SYNC_DIR]
    if objects:
        argv.extend(["--only"] + objects)
    else:
        argv.append("--smart")
    rc = sync_state.main(argv)
    return "sync rc=%d -> %s" % (rc, argv[0])


def t_tia_push(objects, save=False):
    import push_safe
    argv = ["--root", config.SYNC_DIR]
    if save:
        argv.append("--save")
    argv.extend(objects)
    rc = push_safe.main(argv)
    return "push rc=%d（0=成功; 1=dirty 被拦下，需用户确认）" % rc


TOOLS = [
    {"name": "read_text_file", "description": "读任意 UTF-8 文本文件",
     "inputSchema": {"type": "object", "properties": {"path": {"type": "string"}}, "required": ["path"]},
     "fn": lambda a: t_read_text_file(a["path"])},
    {"name": "write_text_file", "description": "写 UTF-8 文本文件",
     "inputSchema": {"type": "object", "properties": {"path": {"type": "string"}, "content": {"type": "string"}},
                     "required": ["path", "content"]},
     "fn": lambda a: t_write_text_file(a["path"], a["content"])},
    {"name": "list_directory", "description": "列目录条目",
     "inputSchema": {"type": "object", "properties": {"path": {"type": "string"}}, "required": ["path"]},
     "fn": lambda a: t_list_directory(a["path"])},
    {"name": "backup_project", "description": "备份 .apXX 工程文件",
     "inputSchema": {"type": "object", "properties": {"project_path": {"type": "string"},
                     "backup_dir": {"type": "string"}}, "required": ["project_path", "backup_dir"]},
     "fn": lambda a: t_backup_project(a["project_path"], a["backup_dir"])},
    {"name": "tia_status", "description": "桥/TIA Portal/工程连接状态",
     "inputSchema": {"type": "object", "properties": {}}, "fn": lambda a: t_tia_status()},
    {"name": "tia_list_objects", "description": "列出工程全部对象树（设备/块/类型/变量表）",
     "inputSchema": {"type": "object", "properties": {}}, "fn": lambda a: t_tia_list_objects()},
    {"name": "tia_read_object", "description": "读单个对象全文（SCL 源码或 XML）。路径如 PLC_1/Blocks/FB_Motor",
     "inputSchema": {"type": "object", "properties": {"path": {"type": "string"}}, "required": ["path"]},
     "fn": lambda a: t_tia_read_object(a["path"])},
    {"name": "tia_write_object", "description": "写/建对象。content 为 SCL 源码（文本）或导出 XML（< 开头）。路径如 PLC_1/Blocks/Station/FB_Motor",
     "inputSchema": {"type": "object", "properties": {"path": {"type": "string"}, "content": {"type": "string"}},
                     "required": ["path", "content"]},
     "fn": lambda a: t_tia_write_object(a["path"], a["content"])},
    {"name": "tia_delete_object", "description": "删除对象",
     "inputSchema": {"type": "object", "properties": {"path": {"type": "string"}}, "required": ["path"]},
     "fn": lambda a: t_tia_delete_object(a["path"])},
    {"name": "tia_compile", "description": "编译 PLC 软件，返回错误/警告统计与明细",
     "inputSchema": {"type": "object", "properties": {"device": {"type": "string"}}},
     "fn": lambda a: t_tia_compile(a.get("device"))},
    {"name": "tia_save", "description": "保存工程到磁盘",
     "inputSchema": {"type": "object", "properties": {}}, "fn": lambda a: t_tia_save()},
    {"name": "tia_open_project", "description": "打开 .apXX 工程（旧版本自动升级）",
     "inputSchema": {"type": "object", "properties": {"path": {"type": "string"}}, "required": ["path"]},
     "fn": lambda a: t_tia_open_project(a["path"])},
    {"name": "tia_sync", "description": "工程 → 本地镜像（plc_live）。objects 为空=增量全量",
     "inputSchema": {"type": "object", "properties": {"objects": {"type": "array", "items": {"type": "string"}},
                     "out_dir": {"type": "string"}}},
     "fn": lambda a: t_tia_sync(a.get("objects"), a.get("out_dir"))},
    {"name": "tia_push", "description": "本地镜像 → 工程（dirty 检测保护；save=true 落盘）",
     "inputSchema": {"type": "object", "properties": {"objects": {"type": "array", "items": {"type": "string"}},
                     "save": {"type": "boolean"}}, "required": ["objects"]},
     "fn": lambda a: t_tia_push(a["objects"], a.get("save", False))},
]

TOOL_MAP = {t["name"]: t for t in TOOLS}

# ---------------- JSON-RPC ----------------

def reply(rid, result=None, error=None):
    msg = {"jsonrpc": "2.0", "id": rid}
    if error is not None:
        msg["error"] = error
    else:
        msg["result"] = result
    sys.stdout.write(json.dumps(msg, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def handle(msg):
    rid = msg.get("id")
    method = msg.get("method", "")
    params = msg.get("params") or {}

    if method == "initialize":
        reply(rid, {"protocolVersion": params.get("protocolVersion", "2024-11-05"),
                    "capabilities": {"tools": {}},
                    "serverInfo": {"name": "tiaportal-mcp", "version": "1.0.0"}})
    elif method == "tools/list":
        reply(rid, {"tools": [{"name": t["name"], "description": t["description"],
                               "inputSchema": t["inputSchema"]} for t in TOOLS]})
    elif method == "tools/call":
        name = params.get("name")
        args = params.get("arguments") or {}
        tool = TOOL_MAP.get(name)
        if not tool:
            reply(rid, error={"code": -32601, "message": "unknown tool: %s" % name})
            return
        try:
            text = tool["fn"](args)
            reply(rid, {"content": [{"type": "text", "text": str(text)}]})
        except Exception as e:
            reply(rid, {"content": [{"type": "text", "text": "ERR %s" % e}], "isError": True})
    elif method in ("notifications/initialized", "notifications/cancelled"):
        pass                                    # 通知无需回复
    elif method == "ping":
        reply(rid, {})
    else:
        if rid is not None:
            reply(rid, error={"code": -32601, "message": "unknown method: %s" % method})


def main():
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except Exception:
            continue
        handle(msg)


if __name__ == "__main__":
    main()
