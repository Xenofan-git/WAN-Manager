"""Browser session login and explicit HTTP Basic authentication for API clients."""
from __future__ import annotations

import hashlib
import hmac
import json
import logging
import threading
import time
from datetime import timedelta
from urllib.parse import urlsplit

from flask import Flask, Response, g, jsonify, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash

from .. import config
from ._common import client_ip
from .csrf import CSRF_COOKIE_NAME, _origin_allowed

_logger = logging.getLogger(__name__)
_SESSION_USER = "wan_manager_user"
_SESSION_PROOF = "wan_manager_proof"


def _credentials() -> tuple[str, str] | None:
    try:
        data = json.loads(config.AUTH_FILE.read_text(encoding="utf-8"))
        name, password_hash = data["username"], data["password_hash"]
        if not isinstance(name, str) or not name or not isinstance(password_hash, str):
            return None
        if not password_hash.startswith("scrypt:"):
            return None
        return name, password_hash
    except (OSError, ValueError, KeyError, TypeError):
        return None


def _form_csrf_valid() -> bool:
    cookie = request.cookies.get(CSRF_COOKIE_NAME, "")
    token = request.form.get("csrf_token", "")
    if not cookie or not token or len(token) > 128:
        _logger.info("WAN Manager form CSRF: missing browser cookie or token")
        return False
    if not hmac.compare_digest(cookie.encode(), token.encode()):
        _logger.info("WAN Manager form CSRF: token mismatch")
        return False
    if _origin_allowed():
        return True
    # Native HTTPS forms may omit Origin/Referer or send Origin: null due to
    # browser privacy policy. Accept only browser-generated SAME-ORIGIN fetch
    # metadata, an explicitly trusted Host, and the matching strict cookie.
    # An explicit foreign Origin/Referer is never overridden.
    origin = request.headers.get("Origin", "")
    referer = request.headers.get("Referer", "")
    try:
        host = urlsplit("//" + request.host).hostname
    except ValueError:
        host = None
    if (origin in ("", "null") and not referer
            and request.headers.get("Sec-Fetch-Site") == "same-origin"
            and host in config.CSRF_ALLOWED_HOSTS):
        return True
    _logger.info("WAN Manager form CSRF: origin/fetch metadata rejected")
    return False


def install_auth(app: Flask) -> None:
    try:
        secret = config.SESSION_KEY_FILE.read_bytes()
        if len(secret) != 32:
            raise ValueError("invalid session signing key")
        app.secret_key = secret
    except (OSError, ValueError):
        _logger.warning("WAN Manager session key unavailable; login locked")
    app.config.update(
        SESSION_COOKIE_NAME="wan_manager_session",
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SECURE=config.CSRF_COOKIE_SECURE,
        SESSION_COOKIE_SAMESITE="Strict",
        PERMANENT_SESSION_LIFETIME=timedelta(hours=12),
        SESSION_REFRESH_EACH_REQUEST=False,
    )
    failures: dict[str, tuple[float, int]] = {}
    lock = threading.Lock()

    def proof(password_hash: str) -> str:
        # Never put the password hash or password in the signed browser cookie.
        return hmac.new(app.secret_key, password_hash.encode(), hashlib.sha256).hexdigest()

    def session_valid(creds: tuple[str, str]) -> bool:
        if not app.secret_key:
            return False
        return (session.get(_SESSION_USER) == creds[0]
                and isinstance(session.get(_SESSION_PROOF), str)
                and hmac.compare_digest(session[_SESSION_PROOF], proof(creds[1])))

    def verify(creds: tuple[str, str], username: str, password: str) -> str:
        ip, now = client_ip(), time.monotonic()
        with lock:
            if len(failures) >= 1024:
                for key in list(failures):
                    if now - failures[key][0] >= 60:
                        failures.pop(key)
            start, count = failures.get(ip, (now, 0))
            if now - start >= 60:
                start, count = now, 0
            if count >= 5 or (ip not in failures and len(failures) >= 1024):
                return "limited"
            failures[ip] = (start, count + 1)
        valid = False
        if len(username) <= 128 and len(password) <= 1024:
            try:
                # Perform the password check even if the username is wrong.
                password_ok = check_password_hash(creds[1], password)
                valid = hmac.compare_digest(username.encode(), creds[0].encode()) and password_ok
            except (ValueError, TypeError):
                valid = False
        if valid:
            with lock:
                failures.pop(ip, None)
            return "ok"
        _logger.warning("WAN Manager authentication rejected")
        return "invalid"

    def login_page(message: str = "", status: int = 200, locked: bool = False):
        response = app.make_response((render_template(
            "login.html.j2", error=message, locked=locked
        ), status))
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "same-origin"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; style-src 'self'; form-action 'self'; "
            "frame-ancestors 'none'; base-uri 'none'"
        )
        return response

    @app.before_request
    def authenticate():
        # Login styling may be fetched before an administrator is authenticated.
        if request.path in ("/static/css/failover.css", "/static/css/login.css"):
            return None
        creds = _credentials()
        if creds is None or not app.secret_key:
            if request.path in ("/", "/login"):
                return login_page("Администратор ещё не настроен.", 503, locked=True)
            return jsonify({"error": "administrator_not_configured"}), 503
        g.wm_credentials = creds
        if request.path == "/login":
            return None
        if session_valid(creds):
            return None
        session.clear()
        if request.path in ("/", "/logout"):
            # Never send a WWW-Authenticate challenge to a browser page.
            return redirect(url_for("wan_login"))
        # Explicit Basic credentials remain available for API clients only.
        if request.path.startswith("/api/") or request.path == "/health":
            auth = request.authorization
            if auth and auth.type == "basic" and auth.username is not None and auth.password is not None:
                result = verify(creds, auth.username, auth.password)
                if result == "ok":
                    return None
                if result == "limited":
                    return Response("Too many authentication attempts", 429, {"Retry-After": "60"})
            return jsonify({"error": "authentication_required"}), 401
        return jsonify({"error": "authentication_required"}), 401

    @app.route("/login", methods=("GET", "POST"))
    def wan_login():
        creds = g.wm_credentials
        if request.method == "GET":
            if session_valid(creds):
                return redirect(url_for("index"))
            return login_page()
        if request.content_length is None or request.content_length > 16384:
            return login_page("Недопустимый размер запроса.", 413)
        if not _form_csrf_valid():
            return login_page("Обновите страницу и повторите вход.", 403)
        result = verify(creds, request.form.get("username", ""), request.form.get("password", ""))
        if result == "limited":
            response = login_page("Слишком много попыток. Попробуйте через минуту.", 429)
            response.headers["Retry-After"] = "60"
            return response
        if result != "ok":
            return login_page("Неверный логин или пароль.", 401)
        session.clear()
        session.permanent = True
        session[_SESSION_USER] = creds[0]
        session[_SESSION_PROOF] = proof(creds[1])
        return redirect(url_for("index"), code=303)

    @app.post("/logout")
    def wan_logout():
        if not _form_csrf_valid():
            return jsonify({"error": "csrf_failed"}), 403
        session.clear()
        return redirect(url_for("wan_login"), code=303)

    @app.after_request
    def never_cache_private(response: Response):
        if request.path.startswith("/api/") or request.path in ("/", "/login", "/logout", "/health"):
            response.headers["Cache-Control"] = "no-store"
        return response
