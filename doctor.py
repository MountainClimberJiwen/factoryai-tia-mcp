# -*- coding: utf-8 -*-
"""doctor.py — 环境自检。新机器装完先跑这个，缺什么一目了然。

    python doctor.py

检查项：Python / 配置项 / TIA Portal 安装 / Openness DLL / 桥可执行文件与编译器 /
        工程文件 / 桥端口 / 目录可写
退出码：0 全通过（或有非致命警告）；1 有致命问题
"""
from __future__ import print_function

import io
import os
import socket
import sys

import config

OK = "[ OK ]"
WARN = "[WARN]"
FAIL = "[FAIL]"

problems = []
warnings = []


def check(cond, ok_msg, fail_msg, fatal=True):
    if cond:
        print("%s %s" % (OK, ok_msg))
        return True
    print("%s %s" % (FAIL if fatal else WARN, fail_msg))
    (problems if fatal else warnings).append(fail_msg)
    return False


def port_open(timeout=1.5):
    s = socket.socket()
    s.settimeout(timeout)
    try:
        s.connect(("127.0.0.1", config.PORT))
        return True
    except Exception:
        return False
    finally:
        try:
            s.close()
        except Exception:
            pass


def find_compiler():
    """找可用的 C# 编译器：dotnet / VS2022 Roslyn / .NET Framework csc。"""
    for d in (os.environ.get("PATH", "").split(os.pathsep)):
        if os.path.exists(os.path.join(d, "dotnet.exe")):
            return "dotnet: " + os.path.join(d, "dotnet.exe")
    vs = r"C:\Program Files\Microsoft Visual Studio\2022"
    if os.path.isdir(vs):
        for ed in os.listdir(vs):
            p = os.path.join(vs, ed, "MSBuild", "Current", "Bin", "Roslyn", "csc.exe")
            if os.path.exists(p):
                return "vs2022 roslyn: " + p
    fw = r"C:\Windows\Microsoft.NET\Framework64\v4.0.30319\csc.exe"
    if os.path.exists(fw):
        return "framework csc: " + fw
    return None


def tia_running():
    """TIA Portal 进程是否在跑（不依赖桥）。"""
    try:
        import subprocess
        out = subprocess.check_output(["tasklist", "/FI", "IMAGENAME eq Siemens.Simatic.PlcProgramming.Application.exe"],
                                      stderr=subprocess.STDOUT)
        return b"Siemens" in out
    except Exception:
        return None


def main():
    print("=" * 66)
    print("TIA Portal MCP 环境自检")
    print("=" * 66)

    print("\n-- 运行环境 --")
    if sys.platform.startswith("win"):
        print("%s Windows" % OK)
    else:
        check(False, "", "TIA Portal 只运行在 Windows", fatal=True)
    check(sys.version_info >= (3, 6), "Python %s" % sys.version.split()[0],
          "Python 版本过低（需 3.6+）: %s" % sys.version)
    import struct
    check(struct.calcsize("P") * 8 == 64, "Python 64 位",
          "Python 不是 64 位（Openness 要求与 TIA 位数一致）")

    print("\n-- 配置（可用环境变量覆盖）--")
    for k, v in config.summary():
        print("  %-20s = %s" % (k, v))

    print("\n-- TIA Portal 安装 --")
    check(os.path.isdir(config.PORTAL_DIR), "TIA Portal 目录存在",
          "TIA Portal 目录不存在: %s（设 TIA_PORTAL_DIR）" % config.PORTAL_DIR)
    check(os.path.exists(config.OPENNESS_DLL), "Siemens.Engineering.dll 存在",
          "Openness DLL 不存在: %s（设 TIA_OPENNESS_DIR）" % config.OPENNESS_DLL)

    print("\n-- 桥（TiaBridge.exe）--")
    if os.path.exists(config.BRIDGE_EXE):
        print("%s TiaBridge.exe 已编译: %s" % (OK, config.BRIDGE_EXE))
    else:
        comp = find_compiler()
        if comp:
            check(False, "", "TiaBridge.exe 未编译；可用编译器: %s（跑 bridge\\build_bridge.cmd）" % comp,
                  fatal=False)
        else:
            check(False, "", "TiaBridge.exe 未编译且找不到 C# 编译器（dotnet/VS2022/Framework）", fatal=True)

    proj = config.project_path()
    if proj:
        check(os.path.exists(proj), "工程文件存在: %s" % proj,
              "工程文件不存在: %s（改 bridge_target.txt 或设 TIA_PROJECT）" % proj, fatal=False)
    else:
        check(False, "", "未配置工程路径：写 bridge_target.txt 或设 TIA_PROJECT", fatal=False)

    print("\n-- 目录可写 --")
    try:
        t = os.path.join(config.MCP_DIR, "_doctor_tmp.txt")
        io.open(t, "w", encoding="utf-8").write(u"ok")
        os.remove(t)
        print("%s MCP 目录可写（日志/暂存文件需要）" % OK)
    except Exception as e:
        print("%s MCP 目录不可写: %s" % (FAIL, e))
        problems.append("MCP 目录不可写")

    print("\n-- 桥在线状态 --")
    if port_open():
        try:
            import bridge_client as bc
            pong = bc.ping()
            print("%s 桥已在线: %s" % (OK, pong))
            if "NO_TIA" in pong:
                print("%s 桥未连 TIA Portal（TIA 未启动）；python open_bridge.py --start-tia 可拉起" % WARN)
                warnings.append("TIA 未启动")
        except Exception as e:
            print("%s 端口 %d 有响应但 PING 失败: %s" % (WARN, config.PORT, e))
            warnings.append("桥响应异常")
    else:
        print("%s 桥未启动（端口 %d 未监听）—— 属正常，用 open_bridge.py 启动" % (WARN, config.PORT))
        warnings.append("桥未启动")

    r = tia_running()
    if r is True:
        print("%s TIA Portal 进程在运行" % OK)
    elif r is False:
        print("%s TIA Portal 未运行（桥可经 STARTTIA 拉起，首次约 1~2 分钟）" % WARN)

    print("\n-- 结论 --")
    if problems:
        print("%s 有 %d 个致命问题，先修：" % (FAIL, len(problems)))
        for p in problems:
            print("   - %s" % p)
        return 1
    print("%s 环境就绪。" % OK)
    if warnings:
        print("   提示：")
        for w in warnings:
            print("   - %s" % w)
    print("\n下一步：python open_bridge.py    # 启动桥（必要时 --start-tia 拉起 TIA）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
