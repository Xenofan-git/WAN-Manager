"""Mandatory HTTP Basic auth for the loopback backend; use HTTPS in the LAN."""
from __future__ import annotations

import hmac
import json
import logging
import threading
import time

from flask import Flask, Response, jsonify, request
from werkzeug.security import check_password_hash

from .. import config
from ._common import client_ip

_logger = logging.getLogger(__name__)


def install_auth(app: Flask) -> None:
    failures: dict[str, tuple[float, int]] = {}
    lock = threading.Lock()

    @app.before_request
    def authenticate():
        try:
            data = json.loads(config.AUTH_FILE.read_text(encoding="utf-8"))
            username, password_hash = data["username"], data["password_hash"]
            if not isinstance(username, str) or not username or not isinstance(password_hash, str):
                raise ValueError("invalid credential file")
            if not password_hash.startswith("scrypt:"):
                raise ValueError("invalid password hash")
        except (OSError, ValueError, KeyError, TypeError):
            return jsonify({"error": "administrator_not_configured"}), 503

        ip = client_ip()
        now = time.monotonic()
        auth = request.authorization
        with lock:
            # Bound memory and discard expired buckets.
            if len(failures) >= 1024:
                for key in list(failures):
                    if now - failures[key][0] >= 60:
                        failures.pop(key)
            start, count = failures.get(ip, (now, 0))
            if now - start >= 60:
                start, count = now, 0
            if count >= 5 or (ip not in failures and len(failures) >= 1024):
                return Response("Too many authentication attempts", 429, {"Retry-After": "60"})

        if (
            auth is not None
            and auth.type == "basic"
            and auth.username is not None
            and auth.password is not None
            and len(auth.password) <= 1024
            and hmac.compare_digest(auth.username.encode(), username.encode())
            and check_password_hash(password_hash, auth.password)
        ):
            with lock:
                failures.pop(ip, None)
            return None

        # No credentials on an initial browser request must not count as a
        # bad password (the first 401 opens the browser's login prompt).
        if auth is not None:
            with lock:
                failures[ip] = (start, count + 1)
            _logger.warning("WAN Manager authentication rejected")
        return Response("Authorization required", 401, {
            "WWW-Authenticate": 'Basic realm="WAN Manager", charset="UTF-8"',
            "Cache-Control": "no-store",
        })
