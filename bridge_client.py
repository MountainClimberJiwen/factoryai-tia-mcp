# -*- coding: utf-8 -*-
"""bridge_client.py — 与 TiaBridge（TIA Portal Openness 桥）通信的最小客户端。

协议：单行命令发过去，读到连接关闭即完整回复。
"""
import socket

try:
    import config
    PORT = config.PORT
except Exception:          # 单独拷贝到别处时仍可用
    PORT = 52019


def cmd(command, timeout=30):
    s = socket.socket()
    s.settimeout(timeout)
    s.connect(("127.0.0.1", PORT))
    s.sendall(command.encode("utf-8") + b"\n")
    buf = b""
    try:
        while True:
            d = s.recv(65536)
            if not d:
                break
            buf += d
    except socket.timeout:
        pass
    finally:
        s.close()
    return buf.decode("utf-8", "replace").rstrip("\n")


def ping():
    return cmd("PING", timeout=8)


def bridge_online():
    """桥进程在线（不一定连着 TIA）。"""
    try:
        return ping().startswith("PONG")
    except Exception:
        return False


def tia_online():
    """桥在线且已 attach 到 TIA Portal。"""
    try:
        return "NO_TIA" not in ping()
    except Exception:
        return False
