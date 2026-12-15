# -*- coding: utf-8 -*-
"""config.py — tiaportal_mcp 的集中配置（全部可用环境变量覆盖）。

设计约定：
  * 换一台机器只改「环境变量」或本文件顶部的默认值，其余脚本不用动；
  * 所有路径都从「本文件所在目录」推导，整个目录可解压到任何位置。

环境变量一览：
  TIA_PORTAL_DIR     TIA Portal 安装根目录（默认 C:\\Program Files\\Siemens\\Automation\\Portal V19）
  TIA_OPENNESS_DIR   Siemens.Engineering.dll 所在目录（默认 <TIA_PORTAL_DIR>\\Bin\\PublicAPI）
  TIA_PROJECT        目标 .apXX 工程绝对路径（桥启动时自动打开）
  TIA_MCP_DIR        本 MCP 目录（一般不用设，默认=本文件所在目录）
  TIA_PORT           桥的 TCP 端口（默认 52019）
  TIA_WORK           工作根目录（默认=当前工作目录）
  TIA_SYNC_DIR       代码镜像输出目录（默认 <WORK>/plc_live）
  TIA_BASELINE_DIR   push 安全基线目录（默认 <WORK>/.ide_baseline）
"""
import io
import os

MCP_DIR = os.environ.get("TIA_MCP_DIR") or os.path.dirname(os.path.abspath(__file__))

PORTAL_DIR = os.environ.get("TIA_PORTAL_DIR") or \
    r"C:\Program Files\Siemens\Automation\Portal V19"
OPENNESS_DIR = os.environ.get("TIA_OPENNESS_DIR") or \
    os.path.join(PORTAL_DIR, "Bin", "PublicAPI")
OPENNESS_DLL = os.path.join(OPENNESS_DIR, "Siemens.Engineering.dll")

PORT = int(os.environ.get("TIA_PORT") or 52019)

WORK_DIR = os.environ.get("TIA_WORK") or os.getcwd()

BRIDGE_DIR = os.path.join(MCP_DIR, "bridge")
BRIDGE_EXE = os.path.join(BRIDGE_DIR, "TiaBridge.exe")


def _read_target():
    """bridge_target.txt 里记录桥启动时要自动打开的工程路径（utf-8-sig 读，自动剥 BOM）。"""
    p = os.path.join(MCP_DIR, "bridge_target.txt")
    if os.path.exists(p):
        try:
            with io.open(p, "r", encoding="utf-8-sig") as f:
                return f.read().strip()
        except Exception:
            pass
    return ""


def project_path():
    """工程路径优先级：环境变量 > bridge_target.txt > 空。"""
    return os.environ.get("TIA_PROJECT") or _read_target()


def write_target(path):
    """把工程路径写进 bridge_target.txt（桥下次启动即自动打开）。"""
    p = os.path.join(MCP_DIR, "bridge_target.txt")
    with io.open(p, "w", encoding="utf-8") as f:
        f.write(path)
    return p


SYNC_DIR = os.environ.get("TIA_SYNC_DIR") or os.path.join(WORK_DIR, "plc_live")
BASELINE_DIR = os.environ.get("TIA_BASELINE_DIR") or os.path.join(WORK_DIR, ".ide_baseline")


def summary():
    rows = [
        ("TIA_MCP_DIR", MCP_DIR),
        ("TIA_PORTAL_DIR", PORTAL_DIR),
        ("TIA_OPENNESS_DIR", OPENNESS_DIR),
        ("TIA_PROJECT", project_path() or "(未设置)"),
        ("TIA_PORT", str(PORT)),
        ("TIA_WORK", WORK_DIR),
        ("TIA_SYNC_DIR", SYNC_DIR),
        ("TIA_BASELINE_DIR", BASELINE_DIR),
    ]
    return rows
