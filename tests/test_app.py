"""跨平台逻辑测试：用假控制器替换 Win32 音量/窗口后端。

在 Linux/macOS 上也能跑，用来验证鉴权、限速、接口契约。
    python -m pytest tests -q
"""
from __future__ import annotations

import json
import tempfile
from pathlib import Path

import pytest

from app.config import DEFAULTS, Config
from app.security import RateLimiter, SessionStore, hash_password, verify_password
from app.server import create_app


class FakeVolume:
    def __init__(self):
        self.level = 50
        self.muted = False

    def state(self):
        return {"available": True, "level": self.level, "muted": self.muted, "error": None}

    def set_level(self, percent):
        self.level = max(0, min(100, int(percent)))
        return True

    def set_muted(self, muted):
        self.muted = bool(muted)
        return True


class FakeWindow:
    available = True
    error = ""

    class _W:
        def __init__(self, hwnd, title, pid, process, foreground=False, protected=False):
            self.hwnd = hwnd
            self.title = title
            self.pid = pid
            self.process = process
            self.cls = "TestClass"
            self.foreground = foreground
            self.protected = protected

        def to_dict(self):
            return {
                "hwnd": self.hwnd,
                "title": self.title,
                "pid": self.pid,
                "process": self.process,
                "class": self.cls,
                "foreground": self.foreground,
                "protected": self.protected,
            }

    def __init__(self):
        self.closed = []

    def list_windows(self, limit=30):
        return [
            self._W(101, "前台记事本", 1001, "notepad.exe", foreground=True),
            self._W(102, "浏览器", 1002, "chrome.exe"),
            self._W(103, "资源管理器", 1003, "explorer.exe", protected=True),
        ][:limit]

    def close(self, hwnd, force=False):
        self.closed.append((hwnd, force))
        return {"ok": True, "message": "已发送关闭请求", "window": {"hwnd": hwnd}}

    def close_by_position(self, position, force=False):
        mapping = {"foreground": 101, "top": 101, "bottom": 102}
        if position not in mapping:
            return {"ok": False, "message": "未知位置参数"}
        return self.close(mapping[position], force=force)


@pytest.fixture()
def client(tmp_path):
    cfg_path = tmp_path / "config.json"
    cfg = Config(cfg_path, dict(DEFAULTS))
    cfg.set("password_hash", hash_password("test-pass-123"))
    cfg.set("port", 25250)

    volume = FakeVolume()
    windows = FakeWindow()
    app = create_app(cfg, volume=volume, windows=windows)
    app.config["TESTING"] = True
    with app.test_client() as c:
        c.volume = volume
        c.windows = windows
        c.cfg = cfg
        yield c


def login(client, password="test-pass-123"):
    return client.post("/api/login", json={"password": password})


def test_password_hash_roundtrip():
    stored = hash_password("abc")
    assert stored != "abc"
    assert verify_password("abc", stored)
    assert not verify_password("abd", stored)


def test_session_store_expiry():
    store = SessionStore(ttl_minutes=1)
    token = store.create()
    assert store.validate(token)
    store.revoke(token)
    assert not store.validate(token)


def test_rate_limiter_blocks():
    limiter = RateLimiter(max_failures=2, window_seconds=60)
    assert not limiter.blocked("1.2.3.4")
    limiter.fail("1.2.3.4")
    limiter.fail("1.2.3.4")
    assert limiter.blocked("1.2.3.4")
    limiter.reset("1.2.3.4")
    assert not limiter.blocked("1.2.3.4")


def test_state_requires_auth(client):
    response = client.get("/api/state")
    assert response.status_code == 401


def test_login_rejects_wrong_password(client):
    response = login(client, "wrong")
    assert response.status_code == 401
    assert response.get_json()["ok"] is False


def test_login_and_state(client):
    response = login(client)
    assert response.status_code == 200
    assert response.headers["Set-Cookie"].startswith("wtc_session=")

    state = client.get("/api/state").get_json()
    assert state["ok"] is True
    assert state["volume"]["level"] == 50
    assert state["windows"]["foreground"]["pid"] == 1001
    assert state["windows"]["bottom"]["pid"] == 1002
    assert state["server"]["port"] == 25250


def test_volume_set_and_lock(client):
    login(client)
    data = client.post("/api/volume", json={"level": 30}).get_json()
    assert data["volume"]["level"] == 30

    locked = client.post("/api/volume/lock", json={"enabled": True}).get_json()
    assert locked["locked"] is True
    assert locked["volume"]["level"] == 0
    assert locked["volume"]["muted"] is True

    blocked = client.post("/api/volume", json={"level": 80})
    assert blocked.status_code == 409

    client.post("/api/volume/lock", json={"enabled": False})
    assert client.post("/api/volume", json={"level": 80}).get_json()["volume"]["level"] == 80


def test_close_window_by_position(client):
    login(client)
    data = client.post("/api/window/close", json={"position": "top"}).get_json()
    assert data["ok"] is True
    assert client.windows.closed[-1] == (101, False)

    client.post("/api/window/close", json={"hwnd": 102, "force": True})
    assert client.windows.closed[-1] == (102, True)


def test_logout_invalidates_session(client):
    login(client)
    assert client.get("/api/state").status_code == 200
    client.post("/api/logout")
    assert client.get("/api/state").status_code == 401


def test_pages_render(client):
    assert client.get("/login").status_code == 200
    assert client.get("/").status_code == 302
    login(client)
    page = client.get("/")
    assert page.status_code == 200
    assert "WinTray Console" in page.get_data(as_text=True)
