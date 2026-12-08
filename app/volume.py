from __future__ import annotations

import threading
from typing import Any, Dict, Optional


class VolumeController:
    """通过 Core Audio API（IAudioEndpointVolume）控制主音量。

    仅用户态调用，不涉及任何驱动。每次线程首次使用时会单独初始化 COM，
    因为 uvicorn 与托盘分属不同线程。
    """

    def __init__(self) -> None:
        self._local = threading.local()
        self._lock = threading.Lock()
        self._last_error: Optional[str] = None

    # ---- 内部 ----
    def _endpoint(self):
        iface = getattr(self._local, "iface", None)
        if iface is not None:
            return iface
        import comtypes  # noqa: F401
        from ctypes import POINTER, cast
        from comtypes import CLSCTX_ALL
        from pycaw.pycaw import AudioUtilities, IAudioEndpointVolume

        comtypes.CoInitialize()
        device = AudioUtilities.GetSpeakers()
        if device is None:
            raise RuntimeError("未找到音频输出设备")
        activated = device.Activate(IAudioEndpointVolume._iid_, CLSCTX_ALL, None)
        iface = cast(activated, POINTER(IAudioEndpointVolume))
        self._local.iface = iface
        return iface

    def _drop_endpoint(self) -> None:
        self._local.iface = None

    # ---- 对外 ----
    def state(self) -> Dict[str, Any]:
        with self._lock:
            try:
                iface = self._endpoint()
                level = int(round(float(iface.GetMasterVolumeLevelScalar()) * 100))
                muted = bool(iface.GetMute())
                self._last_error = None
                return {"available": True, "level": max(0, min(100, level)), "muted": muted, "error": None}
            except Exception as exc:
                self._drop_endpoint()
                self._last_error = str(exc)
                return {"available": False, "level": 0, "muted": False, "error": self._last_error}

    def set_level(self, percent: int) -> bool:
        percent = max(0, min(100, int(percent)))
        with self._lock:
            try:
                iface = self._endpoint()
                iface.SetMasterVolumeLevelScalar(percent / 100.0, None)
                return True
            except Exception as exc:
                self._drop_endpoint()
                self._last_error = str(exc)
                return False

    def set_muted(self, muted: bool) -> bool:
        with self._lock:
            try:
                iface = self._endpoint()
                iface.SetMute(1 if muted else 0, None)
                return True
            except Exception as exc:
                self._drop_endpoint()
                self._last_error = str(exc)
                return False
