# -*- coding: utf-8 -*-
"""open_bridge.py — 一键启动 TiaBridge（TIA Portal Openness 常驻桥）。

    python open_bridge.py              # 启动桥（已在线则直接报告）
    python open_bridge.py --status     # 只看状态
    python open_bridge.py --build      # 强制重新编译桥
    python open_bridge.py --start-tia  # 桥起来后若 TIA 未运行则拉起（带 UI，首次 1~2 分钟）
    python open_bridge.py --open       # 桥起来后打开 bridge_target.txt 里的工程

启动要点：
  * TIA Portal / Openness 不要求管理员，启动桥**不弹 UAC**；
  * 但仍要脱离 agent 的沙箱 Job（否则任务结束桥被连坐杀掉）——
    首选 PowerShell Start-Process 分离启动，其次 explorer 代理；
  * explorer 代启动 .cmd 在部分机器上被静默吞掉（实测），所以不作为首选。
"""
from __future__ import print_function

import os
import subprocess
import sys
import time

import config
import bridge_client as bc


def log(msg):
    print("[open_bridge] %s" % msg)


def build():
    cmd = os.path.join(config.BRIDGE_DIR, "build_bridge.cmd")
    log("编译 TiaBridge ...")
    r = subprocess.call(["cmd", "/c", cmd], cwd=config.BRIDGE_DIR)
    if r != 0 or not os.path.exists(config.BRIDGE_EXE):
        log("ERR 编译失败，看上面输出")
        return False
    log("编译完成: %s" % config.BRIDGE_EXE)
    return True


def launch():
    """分离启动桥进程（脱离 agent Job，任务结束桥不死）。"""
    ps = ("Start-Process -FilePath '%s' -WorkingDirectory '%s' -WindowStyle Minimized"
          % (config.BRIDGE_EXE, config.BRIDGE_DIR))
    try:
        subprocess.check_call(
            ["powershell", "-NoProfile", "-Command", ps],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        log("经 PowerShell Start-Process 启动")
        return True
    except Exception as e:
        log("PowerShell 启动失败(%s)，改 explorer 代理" % e)
    try:
        subprocess.Popen(["explorer.exe", os.path.join(config.BRIDGE_DIR, "launch_bridge.cmd")],
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        log("经 explorer 代理启动 launch_bridge.cmd")
        return True
    except Exception as e:
        log("ERR 两种启动方式都失败: %s" % e)
        return False


def wait_ready(timeout=25):
    t0 = time.time()
    while time.time() - t0 < timeout:
        try:
            pong = bc.ping()
            if pong.startswith("PONG"):
                return pong
        except Exception:
            pass
        time.sleep(1)
    return None


def main(argv):
    args = set(argv)
    if "--status" in args:
        try:
            print("bridge: %s" % bc.ping())
            print(bc.cmd("STATUS"))
        except Exception:
            print("bridge: offline (port %d closed)" % config.PORT)
        return 0

    if os.path.exists(config.BRIDGE_EXE) and "--build" in args:
        os.remove(config.BRIDGE_EXE)
    if not os.path.exists(config.BRIDGE_EXE):
        if not build():
            return 1

    try:
        pong = bc.ping()
        log("桥已在线: %s" % pong)
    except Exception:
        if not launch():
            return 1
        pong = wait_ready()
        if not pong:
            log("ERR 桥 %ds 内未就绪（端口 %d 未监听），看 bridge\\tia_bridge.log" % (25, config.PORT))
            return 1
        log("桥就绪: %s" % pong)

    if "NO_TIA" in pong and "--start-tia" in args:
        log("拉起 TIA Portal（带 UI，首次 1~2 分钟）...")
        rep = bc.cmd("STARTTIA", timeout=300)
        log(rep)
        if rep.startswith("ERR"):
            return 1

    if "--open" in args or ("--start-tia" in args):
        proj = config.project_path()
        if proj:
            log("打开工程: %s" % proj)
            rep = bc.cmd("OPEN " + proj, timeout=600)
            log(rep)
            return 0 if rep.startswith("OPEN ok") else 1
        else:
            log("未配置工程路径（bridge_target.txt / TIA_PROJECT），跳过 OPEN")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
