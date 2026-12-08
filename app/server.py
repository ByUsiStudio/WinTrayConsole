from __future__ import annotations

import logging
import os
import time
from typing import Optional

from flask import Flask, jsonify, redirect, render_template, request, make_response

from .config import Config, web_dir
from .security import RateLimiter, SessionStore, verify_password
from .volume import VolumeController
from .window import WindowController

LOG = logging.getLogger("wtc.web")

COOKIE_NAME = "wtc_session"
MAX_BODY = 16 * 1024


def create_app(
    config: Config,
    volume: Optional[VolumeController] = None,
    windows: Optional[WindowController] = None,
) -> Flask:
    base = str(web_dir())
    app = Flask(
        __name__,
        template_folder=os.path.join(base, "templates"),
        static_folder=os.path.join(base, "static"),
    )
    app.config["MAX_CONTENT_LENGTH"] = MAX_BODY

    vol = volume or VolumeController()
    win = windows or WindowController()
    sessions = SessionStore(ttl_minutes=int(config.get("session_ttl_minutes") or 720))
    limiter = RateLimiter()

    def client_ip() -> str:
        if config.get("behind_https_proxy"):
            forwarded = (request.headers.get("X-Forwarded-For") or "").split(",")[0].strip()
            if forwarded:
                return forwarded
        return request.remote_addr or "unknown"

    def ip_allowed(ip: str) -> bool:
        allow = config.get("allowed_ips") or []
        return not allow or ip in allow

    def authed() -> bool:
        return sessions.validate(request.cookies.get(COOKIE_NAME))

    def audit(action: str, detail: str = "") -> None:
        LOG.info("audit ip=%s action=%s detail=%s", client_ip(), action, detail)

    # ---------- 页面 ----------
    @app.get("/")
    def index():
        if not authed():
            return redirect("/login")
        return render_template("index.html")

    @app.get("/login")
    def login_page():
        if authed():
            return redirect("/")
        return render_template("login.html")

    # ---------- 认证 ----------
    @app.post("/api/login")
    def api_login():
        ip = client_ip()
        if not ip_allowed(ip):
            return jsonify(ok=False, message="来源地址不被允许"), 403
        if limiter.blocked(ip):
            wait = limiter.retry_after(ip)
            return jsonify(ok=False, message=f"尝试次数过多，请 {wait} 秒后再试"), 429

        payload = request.get_json(silent=True) or {}
        password = str(payload.get("password") or "")
        if not verify_password(password, str(config.get("password_hash") or "")):
            limiter.fail(ip)
            audit("login.failed")
            return jsonify(ok=False, message="口令错误"), 401

        limiter.reset(ip)
        token = sessions.create()
        audit("login.ok")
        response = make_response(jsonify(ok=True))
        response.set_cookie(
            COOKIE_NAME,
            token,
            httponly=True,
            samesite="Lax",
            secure=bool(config.get("behind_https_proxy")),
            max_age=int(config.get("session_ttl_minutes") or 720) * 60,
            path="/",
        )
        return response

    @app.post("/api/logout")
    def api_logout():
        sessions.revoke(request.cookies.get(COOKIE_NAME))
        response = make_response(jsonify(ok=True))
        response.delete_cookie(COOKIE_NAME, path="/")
        return response

    # ---------- 接口 ----------
    def require_auth():
        if not authed():
            return jsonify(ok=False, message="未登录或会话已过期"), 401
        return None

    def same_origin() -> bool:
        origin = request.headers.get("Origin")
        if not origin:
            return True
        host = request.headers.get("Host", "")
        return origin.split("://")[-1] == host

    @app.get("/api/state")
    def api_state():
        denied = require_auth()
        if denied:
            return denied
        items = win.list_windows(limit=30)
        foreground = next((w for w in items if w.foreground), items[0] if items else None)
        closable = [w for w in items if not w.protected]
        return jsonify(
            ok=True,
            volume=vol.state(),
            locked=bool(config.get("lock_volume")),
            windows={
                "available": win.available,
                "error": win.error,
                "count": len(items),
                "foreground": foreground.to_dict() if foreground else None,
                "top": closable[0].to_dict() if closable else None,
                "bottom": closable[-1].to_dict() if len(closable) > 1 else None,
                "items": [w.to_dict() for w in items[:12]],
            },
            server={
                "host": config.get("host"),
                "port": config.get("port"),
                "uptime": int(time.time() - app.config.get("started_at", time.time())),
            },
        )

    @app.post("/api/volume")
    def api_volume():
        denied = require_auth()
        if denied:
            return denied
        if not same_origin():
            return jsonify(ok=False, message="来源校验失败"), 403
        payload = request.get_json(silent=True) or {}
        if "level" in payload:
            level = max(0, min(100, int(payload["level"])))
            if config.get("lock_volume") and level != 0:
                return jsonify(ok=False, message="音量已锁定为 0%，请先解除锁定"), 409
            vol.set_level(level)
            audit("volume.level", str(level))
        if "muted" in payload:
            vol.set_muted(bool(payload["muted"]))
            audit("volume.mute", str(bool(payload["muted"])))
        return jsonify(ok=True, volume=vol.state())

    @app.post("/api/volume/lock")
    def api_volume_lock():
        denied = require_auth()
        if denied:
            return denied
        if not same_origin():
            return jsonify(ok=False, message="来源校验失败"), 403
        payload = request.get_json(silent=True) or {}
        enabled = bool(payload.get("enabled"))
        config.set("lock_volume", enabled)
        if enabled:
            vol.set_level(0)
            vol.set_muted(True)
        audit("volume.lock", str(enabled))
        return jsonify(ok=True, locked=enabled, volume=vol.state())

    @app.post("/api/window/close")
    def api_window_close():
        denied = require_auth()
        if denied:
            return denied
        if not same_origin():
            return jsonify(ok=False, message="来源校验失败"), 403
        payload = request.get_json(silent=True) or {}
        force = bool(payload.get("force"))
        if payload.get("hwnd") is not None:
            result = win.close(int(payload["hwnd"]), force=force)
        else:
            result = win.close_by_position(str(payload.get("position") or ""), force=force)
        audit("window.close", f"hwnd={payload.get('hwnd')} pos={payload.get('position')} force={force} ok={result.get('ok')}")
        return jsonify(result)

    @app.errorhandler(404)
    def not_found(_):
        return jsonify(ok=False, message="接口不存在"), 404

    @app.errorhandler(413)
    def too_large(_):
        return jsonify(ok=False, message="请求体过大"), 413

    app.config["started_at"] = time.time()
    app.extensions["wtc"] = {"config": config, "volume": vol, "windows": win, "sessions": sessions}
    return app
