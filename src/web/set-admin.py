#!/usr/bin/env python3
"""Root-only credential initialization/rotation. No passwords in argv or logs."""
import getpass
import grp
import json
import os
import re
import tempfile
from pathlib import Path

from werkzeug.security import generate_password_hash

if os.geteuid() != 0:
    raise SystemExit("Run with sudo")
path = Path("/etc/linux-dual-wan-failover/web-auth.json")
user = input("WAN Manager administrator [admin]: ").strip() or "admin"
if not re.fullmatch(r"[a-zA-Z0-9_.-]{1,64}", user):
    raise SystemExit("Invalid administrator name")
password = getpass.getpass("Password (at least 12 characters): ")
if len(password) < 12 or len(password) > 1024:
    raise SystemExit("Password must contain 12–1024 characters")
if password != getpass.getpass("Repeat password: "):
    raise SystemExit("Passwords do not match")
fd, name = tempfile.mkstemp(prefix=".web-auth-", dir=path.parent)
try:
    with os.fdopen(fd, "w") as out:
        json.dump({"username": user, "password_hash": generate_password_hash(password)}, out)
        out.flush()
        os.fchown(out.fileno(), 0, grp.getgrnam("failover-web").gr_gid)
        os.fchmod(out.fileno(), 0o640)
        os.fsync(out.fileno())
    os.replace(name, path)
finally:
    Path(name).unlink(missing_ok=True)
print("Administrator configured. Use only a trusted HTTPS endpoint.")
