# -*- mode: python ; coding: utf-8 -*-
# PyInstaller 打包脚本，从项目根目录执行：
#   pyinstaller packaging/app.spec --noconfirm --clean
#
# 注意：spec 里的相对路径以本文件所在目录为基准，因此统一用 SPECPATH 推出项目根。

import os

from PyInstaller.utils.hooks import collect_submodules

ROOT = os.path.abspath(os.path.join(SPECPATH, ".."))
WEB = os.path.join(ROOT, "app", "web")
ICON = os.path.join(SPECPATH, "app.ico")

hidden = [
    "pystray._win32",
    "pystray._util",
    "pycaw.pycaw",
    "pycaw.utils",
    "pycaw.constants",
    "pycaw.api.audioclient",
    "pycaw.api.mmdeviceapi",
    "comtypes",
    "comtypes.client",
    "win32api",
    "win32con",
    "win32gui",
    "win32process",
    "win32com",
    "pythoncom",
    "psutil",
    "bcrypt",
    "waitress",
    "waitress.server",
    "flask",
    "jinja2",
]
hidden += collect_submodules("comtypes.gen")

datas = [
    (os.path.join(WEB, "templates"), os.path.join("app", "web", "templates")),
    (os.path.join(WEB, "static"), os.path.join("app", "web", "static")),
]

a = Analysis(
    [os.path.join(ROOT, "run.py")],
    pathex=[ROOT],
    binaries=[],
    datas=datas,
    hiddenimports=hidden,
    hookspath=[],
    runtime_hooks=[],
    excludes=[
        "tkinter",
        "matplotlib",
        "numpy",
        "pandas",
        "PyQt5",
        "PySide2",
        "PySide6",
        "pytest",
    ],
    noarchive=False,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name="WinTrayConsole",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    icon=ICON,
)
