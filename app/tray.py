from __future__ import annotations

import threading
from typing import Callable, Optional


def _build_image():
    from PIL import Image, ImageDraw

    size = 64
    image = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle([4, 4, 60, 60], radius=14, fill=(76, 141, 255, 255))
    # 三根音量条，中间最高
    bars = [(20, 34, 26, 46), (30, 22, 36, 46), (40, 28, 46, 46)]
    for left, top, right, bottom in bars:
        draw.rounded_rectangle([left, top, right, bottom], radius=2, fill=(255, 255, 255, 235))
    return image


class TrayApp:
    """托盘常驻。所有回调都在托盘线程内执行，避免与 Web 线程互相阻塞。"""

    def __init__(
        self,
        url: str,
        on_quit: Callable[[], None],
        on_unlock: Optional[Callable[[], None]] = None,
        status_provider: Optional[Callable[[], str]] = None,
    ) -> None:
        self.url = url
        self.on_quit = on_quit
        self.on_unlock = on_unlock
        self.status_provider = status_provider
        self.icon = None
        self._stop = threading.Event()

    def _open_console(self, *_):
        import webbrowser

        webbrowser.open(self.url)

    def _quit(self, icon, _item=None):
        try:
            self.on_quit()
        finally:
            icon.stop()

    def _unlock(self, *_):
        if self.on_unlock:
            self.on_unlock()

    def run(self) -> None:
        import pystray

        menu = pystray.Menu(
            pystray.MenuItem("打开控制台", self._open_console, default=True),
            pystray.MenuItem("解除音量锁定", self._unlock),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("退出", self._quit),
        )
        self.icon = pystray.Icon("WinTrayConsole", _build_image(), "WinTray Console", menu)
        self.icon.run()

    def stop(self) -> None:
        if self.icon is not None:
            try:
                self.icon.stop()
            except Exception:
                pass
