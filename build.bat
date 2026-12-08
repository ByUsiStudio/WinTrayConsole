@echo off
setlocal enabledelayedexpansion
chcp 65001 >nul

echo ==========================================
echo   WinTray Console 构建脚本
echo ==========================================
echo.

where py >nul 2>nul
if errorlevel 1 (
    echo [错误] 未找到 Python 启动器 py，请先安装 Python 3.11 或更高版本。
    exit /b 1
)

echo [1/3] 安装依赖...
py -3 -m pip install --upgrade pip >nul
py -3 -m pip install -r requirements.txt
if errorlevel 1 (
    echo [错误] 依赖安装失败。
    exit /b 1
)
py -3 -m pip install pyinstaller
if errorlevel 1 (
    echo [错误] PyInstaller 安装失败。
    exit /b 1
)

echo.
echo [2/3] 打包可执行文件...
py -3 -m PyInstaller packaging\app.spec --noconfirm --clean
if errorlevel 1 (
    echo [错误] PyInstaller 打包失败。
    exit /b 1
)

echo.
echo [3/3] 生成安装包...
set "ISCC="
if exist "%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe" set "ISCC=%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe"
if exist "%ProgramFiles%\Inno Setup 6\ISCC.exe" set "ISCC=%ProgramFiles%\Inno Setup 6\ISCC.exe"

if defined ISCC (
    "%ISCC%" packaging\installer.iss
    if errorlevel 1 (
        echo [警告] Inno Setup 编译失败，仅保留 exe。
    )
) else (
    echo [跳过] 未找到 Inno Setup 6，未生成安装包。
    echo        安装后重跑本脚本，或手动执行：
    echo        iscc packaging\installer.iss
)

echo.
echo ==========================================
echo   构建完成，产物在 dist\ 目录
echo ==========================================
dir /b dist
endlocal
