from __future__ import annotations

import argparse
import logging
import logging.handlers
import sys
import threading
import time
from typing import Optional

from .config import APP_TITLE, DEFAULT_PASSWORD, Config, data_dir
from .security import hash_password
from .server import create_app
from .volume import VolumeController
from .window import WindowController

LOG = logging.getLogger("wtc")


def setup_logging() -> None:
    log_dir = data_dir() / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    handler = logging.handlers.RotatingFileHandler(
        log_dir / "agent.log", maxBytes=1_000_000, backupCount=3, encoding="utf-8"
    )
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s %(message)s"))
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    root.addHandler(handler)
    if not getattr(sys, "frozen", False):
        console = logging.StreamHandler()
        console.setFormatter(logging.Formatter("%(levelname)s %(name)s %(message)s"))
        root.addHandler(console)


class VolumeGuard(threading.Thread):
    """音量锁定守卫：配置锁定期间持续把主音量压到 0 并静音。

    只重写数值，不杀进程、不注入，用户解除锁定后立即停止。
    """

    def __init__(self, config: Config, volume: VolumeController, interval: float = 1.0):
        super().__init__(daemon=True, name="volume-guard")
        self.config = config
        self.volume = volume
        self.interval = interval
        self._stop = threading.Event()

    def stop(self) -> None:
        self._stop.set()

    def run(self) -> None:
        while not self._stop.is_set():
            if self.config.get("lock_volume"):
                state = self.volume.state()
                if state.get("available"):
                    if state.get("level", 0) != 0:
                        self.volume.set_level(0)
                    if not state.get("muted"):
                        self.volume.set_muted(True)
            self._stop.wait(self.interval)


def ensure_password(config: Config, cli_password: Optional[str]) -> None:
    stored = str(config.get("password_hash") or "")
    if cli_password:
        config.set("password_hash", hash_password(cli_password))
        LOG.info("password updated from command line")
        return
    if not stored:
        config.set("password_hash", hash_password(DEFAULT_PASSWORD))
        LOG.info("default password seeded")


def lan_ip() -> str:
    import socket

    try:
        probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        probe.connect(("8.8.8.8", 80))
        ip = probe.getsockname()[0]
        probe.close()
        return ip
    except Exception:
        return "127.0.0.1"


def main(argv: Optional[list] = None) -> int:
    parser = argparse.ArgumentParser(description=f"{APP_TITLE} - 用户态窗口与音量管理工具")
    parser.add_argument("--host", help="监听地址，默认取配置文件")
    parser.add_argument("--port", type=int, help="监听端口，默认取配置文件")
    parser.add_argument("--set-password", metavar="PWD", help="设置控制台口令后退出")
    parser.add_argument("--no-tray", action="store_true", help="不启动托盘，仅运行 Web 控制台")
    args = parser.parse_args(argv)

    setup_logging()
    config = Config.load()

    if args.set_password:
        config.set("password_hash", hash_password(args.set_password))
        print("口令已更新")
        return 0

    ensure_password(config, None)
    if args.host:
        config.set("host", args.host)
    if args.port:
        config.set("port", args.port)

    host = str(config.get("host") or "0.0.0.0")
    port = int(config.get("port") or 25250)

    volume = VolumeController()
    windows = WindowController()
    app = create_app(config, volume=volume, windows=windows)

    guard = VolumeGuard(config, volume)
    guard.start()

    # 端口占用时给出明确提示，而不是抛一堆栈
    import socket

    probe = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    try:
        probe.bind((host if host != "0.0.0.0" else "", port))
    except OSError as exc:
        print(f"端口 {port} 无法绑定：{exc}（可能已被占用）", file=sys.stderr)
        return 3
    finally:
        probe.close()

    from waitress import serve

    server_error: list = []

    def serve_forever():
        try:
            serve(app, host=host, port=port, threads=8, _quiet=True)
        except Exception as exc:
            server_error.append(exc)
            LOG.exception("http server stopped")

    server_thread = threading.Thread(target=serve_forever, name="http", daemon=True)
    server_thread.start()
    time.sleep(0.8)
    if server_error:
        print("控制台启动失败：{}".format(server_error[0]), file=sys.stderr)
        return 2

    local_url = f"http://127.0.0.1:{port}/"
    LOG.info("console listening on %s:%s (lan=%s)", host, port, lan_ip())
    print(f"控制台已启动：{local_url}  局域网：http://{lan_ip()}:{port}/")

    def shutdown() -> None:
        LOG.info("shutdown requested")
        guard.stop()
        config.set("lock_volume", False)

    if args.no_tray:
        try:
            while True:
                time.sleep(1)
        except KeyboardInterrupt:
            shutdown()
        return 0

    try:
        from .tray import TrayApp
    except Exception as exc:
        print("托盘组件不可用，转为仅控制台模式：", exc, file=sys.stderr)
        try:
            while True:
                time.sleep(1)
        except KeyboardInterrupt:
            shutdown()
        return 0

    tray = TrayApp(
        url=local_url,
        on_quit=shutdown,
        on_unlock=lambda: config.set("lock_volume", False),
    )
    try:
        tray.run()
    finally:
        shutdown()
        tray.stop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
