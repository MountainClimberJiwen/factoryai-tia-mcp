@echo off
rem TiaBridge 编译脚本 —— 三级回退：
rem   1) dotnet build（SDK 风格工程）
rem   2) VS2022 Roslyn csc（免 NuGet）
rem   3) .NET Framework 自带 csc（C# 5 语法兼容）
rem 可用环境变量 TIA_OPENNESS_DIR 覆盖 Siemens.Engineering.dll 所在目录。
setlocal
cd /d "%~dp0"

if "%TIA_OPENNESS_DIR%"=="" set "TIA_OPENNESS_DIR=C:\Program Files\Siemens\Automation\Portal V19\Bin\PublicAPI"
if not exist "%TIA_OPENNESS_DIR%\Siemens.Engineering.dll" (
    echo [build_bridge] ERROR: Siemens.Engineering.dll not found in "%TIA_OPENNESS_DIR%"
    echo   set TIA_OPENNESS_DIR to ^<TIA^>\Bin\PublicAPI ^(or PublicAPI\Vxx^) and retry.
    exit /b 1
)

rem --- 1) dotnet SDK ---
where dotnet >nul 2>nul
if %errorlevel%==0 (
    dotnet build TiaBridge.csproj -c Release -v q -p:TiaOpennessDir="%TIA_OPENNESS_DIR%" -o bin 2>nul
    if exist bin\TiaBridge.exe (
        copy /y bin\TiaBridge.exe TiaBridge.exe >nul
        echo [build_bridge] built with dotnet SDK
        exit /b 0
    )
    echo [build_bridge] dotnet build failed, falling back to csc...
)

rem --- 2) VS2022 Roslyn csc ---
set "CSC="
for /d %%E in ("%ProgramFiles%\Microsoft Visual Studio\2022\*") do (
    if exist "%%E\MSBuild\Current\Bin\Roslyn\csc.exe" set "CSC=%%E\MSBuild\Current\Bin\Roslyn\csc.exe"
)
if not "%CSC%"=="" goto :compile

rem --- 3) .NET Framework 自带 csc ---
if exist "%SystemRoot%\Microsoft.NET\Framework64\v4.0.30319\csc.exe" (
    set "CSC=%SystemRoot%\Microsoft.NET\Framework64\v4.0.30319\csc.exe"
)
if "%CSC%"=="" (
    echo [build_bridge] ERROR: no C# compiler found (dotnet SDK / VS2022 / .NET Framework)
    exit /b 1
)

:compile
echo [build_bridge] using %CSC%
"%CSC%" /nologo /target:exe /platform:anycpu /out:TiaBridge.exe Program.cs ^
    /reference:"%TIA_OPENNESS_DIR%\Siemens.Engineering.dll" ^
    /reference:"%TIA_OPENNESS_DIR%\Siemens.Engineering.Hmi.dll"
if errorlevel 1 exit /b 1
echo [build_bridge] built TiaBridge.exe OK
exit /b 0
