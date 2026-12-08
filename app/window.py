from __future__ import annotations

import os
import threading
from dataclasses import dataclass
from typing import Dict, List, Optional

# 受保护进程：关闭这些窗口会导致系统或资源管理器异常，直接拒绝
PROTECTED = {
    "system",
    "registry",
    "smss.exe",
    "csrss.exe",
    "wininit.exe",
    "winlogon.exe",
    "services.exe",
    "lsass.exe",
    "dwm.exe",
    "fontdrvhost.exe",
    "sihost.exe",
    "ctfmon.exe",
    "explorer.exe",
    "securityhealthservice.exe",
    "wintrayconsole.exe",
}

PROTECTED_CLASSES = {
    "Progman",
    "WorkerW",
    "Shell_TrayWnd",
    "Shell_SecondaryTrayWnd",
    "Windows.UI.Core.CoreWindow",
}

DWMWA_CLOAKED = 14


@dataclass
class WindowInfo:
    hwnd: int
    title: str
    pid: int
    process: str
    cls: str
    foreground: bool

    def to_dict(self) -> Dict:
        return {
            "hwnd": self.hwnd,
            "title": self.title,
            "pid": self.pid,
            "process": self.process,
            "class": self.cls,
            "foreground": self.foreground,
            "protected": self.protected,
        }

    @property
    def protected(self) -> bool:
        return self.process.lower() in PROTECTED or self.cls in PROTECTED_CLASSES


class WindowController:
    """顶层窗口枚举与关闭。全部走用户态 Win32 API，不涉及驱动。"""

    def __init__(self, self_pid: Optional[int] = None) -> None:
        self.self_pid = self_pid or os.getpid()
        self._lock = threading.RLock()
        self._available = False
        self._error = ""
        # 仅探测模块是否可导入，真正调用都在方法内完成
        try:
            import importlib.util

            missing = [
                name
                for name in ("win32gui", "win32process", "win32con")
                if importlib.util.find_spec(name) is None
            ]
            if missing:
                raise ImportError("缺少模块: " + ", ".join(missing))
            self._available = True
        except Exception as exc:  # 非 Windows 环境
            self._error = str(exc)

    @property
    def available(self) -> bool:
        return self._available

    @property
    def error(self) -> str:
        return self._error

    # ---------------- 内部 ----------------
    def _process_name(self, pid: int) -> str:
        try:
            import psutil

            return psutil.Process(pid).name()
        except Exception:
            return "unknown"

    def _is_cloaked(self, hwnd: int) -> bool:
        # UWP 应用常留下不可见的影子窗口，需要用 DWM 属性剔除
        try:
            import ctypes
            import ctypes.wintypes

            value = ctypes.c_int(0)
            res = ctypes.windll.dwmapi.DwmGetWindowAttribute(
                ctypes.wintypes.HWND(hwnd),
                ctypes.c_int(DWMWA_CLOAKED),
                ctypes.byref(value),
                ctypes.sizeof(value),
            )
            return res == 0 and value.value != 0
        except Exception:
            return False

    def _ex_style(self, hwnd: int) -> int:
        import win32con
        import win32gui

        try:
            return win32gui.GetWindowLong(hwnd, win32con.GWL_EXSTYLE)
        except Exception:
            try:
                return win32gui.GetWindowLongPtr(hwnd, win32con.GWL_EXSTYLE)
            except Exception:
                return 0

    def _describe(self, hwnd: int, foreground: int) -> Optional[WindowInfo]:
        import win32con
        import win32gui
        import win32process

        if not win32gui.IsWindow(hwnd) or not win32gui.IsWindowVisible(hwnd):
            return None
        title = win32gui.GetWindowText(hwnd) or ""
        if not title.strip():
            return None
        cls = win32gui.GetClassName(hwnd) or ""
        if cls in PROTECTED_CLASSES:
            return None
        if self._ex_style(hwnd) & win32con.WS_EX_TOOLWINDOW:
            return None
        if self._is_cloaked(hwnd):
            return None
        _, pid = win32process.GetWindowThreadProcessId(hwnd)
        if pid == self.self_pid:
            return None
        return WindowInfo(
            hwnd=int(hwnd),
            title=title[:160],
            pid=int(pid),
            process=self._process_name(pid),
            cls=cls,
            foreground=(hwnd == foreground),
        )

    # ---------------- 对外 ----------------
    def list_windows(self, limit: int = 30) -> List[WindowInfo]:
        if not self._available:
            return []
        import win32gui

        with self._lock:
            try:
                foreground = win32gui.GetForegroundWindow()
                items: List[WindowInfo] = []
                hwnd = win32gui.GetTopWindow(0)
                guard = 0
                while hwnd and guard < 4000:
                    guard += 1
                    info = self._describe(hwnd, foreground)
                    if info is not None:
                        items.append(info)
                        if len(items) >= limit:
                            break
                    hwnd = win32gui.GetWindow(hwnd, 2)  # GW_HWNDNEXT
                return items
            except Exception as exc:
                self._error = str(exc)
                return []

    def foreground(self) -> Optional[WindowInfo]:
        items = self.list_windows(limit=60)
        for item in items:
            if item.foreground:
                return item
        return items[0] if items else None

    def close(self, hwnd: int, force: bool = False) -> Dict:
        """先发 WM_CLOSE 让程序自行保存退出；force=True 时强制结束进程。"""
        if not self._available:
            return {"ok": False, "message": "窗口控制不可用：" + self._error}
        import win32api
        import win32con
        import win32gui
        import win32process

        target: Optional[WindowInfo] = None
        for item in self.list_windows(limit=200):
            if item.hwnd == hwnd:
                target = item
                break
        if target is None:
            return {"ok": False, "message": "窗口已不存在或不在可控列表中"}
        if target.protected:
            return {"ok": False, "message": "该进程受保护，拒绝操作：" + target.process}

        try:
            if force:
                handle = win32api.OpenProcess(win32con.PROCESS_TERMINATE, False, target.pid)
                win32process.TerminateProcess(handle, 0)
                win32api.CloseHandle(handle)
                return {"ok": True, "message": "已结束进程", "window": target.to_dict()}
            win32gui.PostMessage(hwnd, win32con.WM_CLOSE, 0, 0)
            return {"ok": True, "message": "已发送关闭请求", "window": target.to_dict()}
        except Exception as exc:
            return {"ok": False, "message": "关闭失败：" + str(exc)}

    def close_by_position(self, position: str, force: bool = False) -> Dict:
        items = [w for w in self.list_windows(limit=200) if not w.protected]
        if not items:
            return {"ok": False, "message": "没有可操作的窗口（受保护窗口已排除）"}
        if position == "foreground":
            target = next((w for w in items if w.foreground), items[0])
        elif position == "top":
            target = items[0]
        elif position == "bottom":
            target = items[-1]
        else:
            return {"ok": False, "message": "未知位置参数"}
        return self.close(target.hwnd, force=force)
