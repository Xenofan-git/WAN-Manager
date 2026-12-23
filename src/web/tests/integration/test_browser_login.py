import json

from werkzeug.security import generate_password_hash

from web import config
from web.app import create_app
from web.middleware.csrf import CSRF_COOKIE_NAME

PASSWORD = "synthetic-browser-only"
BASE = "https://localhost"
ORIGIN = {"Origin": BASE}


def configure(password=PASSWORD):
    config.AUTH_FILE.write_text(json.dumps({
        "username": "admin", "password_hash": generate_password_hash(password),
    }))


def form(client, password=PASSWORD, **kwargs):
    token = client.get_cookie(CSRF_COOKIE_NAME, domain="localhost").value
    return client.post("/login", base_url=BASE, headers=ORIGIN, data={
        "username": "admin", "password": password, "csrf_token": token,
    }, **kwargs)


def test_styled_login_and_session(fresh_state):
    configure()
    with create_app().test_client() as client:
        res = client.get("/", base_url=BASE)
        assert res.status_code == 302 and res.location == "/login"
        assert "WWW-Authenticate" not in res.headers
        res = client.get("/login", base_url=BASE)
        assert res.status_code == 200
        assert res.headers["Referrer-Policy"] == "same-origin"
        assert 'name="password"' in res.get_data(as_text=True)
        assert 'name="csrf_token"' in res.get_data(as_text=True)
        assert "login.css" in res.get_data(as_text=True)
        assert client.get("/static/css/login.css", base_url=BASE).status_code == 200
        assert client.get("/api/state", base_url=BASE).status_code == 401
        assert client.post("/login", base_url=BASE, data={"username":"admin","password":PASSWORD}).status_code == 403
        wrong = form(client, "wrong")
        assert wrong.status_code == 401 and "WWW-Authenticate" not in wrong.headers
        good = form(client)
        assert good.status_code == 303 and good.location == "/"
        cookie = " ".join(good.headers.getlist("Set-Cookie"))
        assert "wan_manager_session=" in cookie
        assert "HttpOnly" in cookie and "Secure" in cookie and "SameSite=Strict" in cookie
        assert client.get("/", base_url=BASE).status_code == 200
        assert client.get("/api/state", base_url=BASE).status_code == 200
        assert client.get("/login", base_url=BASE).status_code == 302
        assert client.post("/logout", base_url=BASE, data={}).status_code == 403
        token = client.get_cookie(CSRF_COOKIE_NAME, domain="localhost").value
        assert client.post("/logout", base_url=BASE, headers=ORIGIN, data={"csrf_token":token}).status_code == 303
        assert client.get("/api/state", base_url=BASE).status_code == 401


def test_password_change_invalidates_session(fresh_state):
    configure()
    with create_app().test_client() as client:
        client.get("/login", base_url=BASE)
        assert form(client).status_code == 303
        configure("synthetic-second-password")
        assert client.get("/", base_url=BASE).status_code == 302


def test_missing_session_key_fails_closed(fresh_state):
    configure()
    config.SESSION_KEY_FILE.unlink()
    with create_app().test_client() as client:
        assert client.get("/", base_url=BASE).status_code == 503
        assert client.get("/api/state", base_url=BASE).status_code == 503


def test_origin_and_rate_limit(fresh_state):
    configure()
    with create_app().test_client() as client:
        client.get("/login", base_url=BASE)
        token = client.get_cookie(CSRF_COOKIE_NAME, domain="localhost").value
        assert client.post("/login", base_url=BASE, headers={"Origin":"https://evil.example"}, data={
            "username":"admin", "password":PASSWORD, "csrf_token":token
        }).status_code == 403
        for _ in range(5):
            assert form(client, "wrong").status_code == 401
        assert form(client).status_code == 429

def test_native_form_browser_metadata_and_csrf_namespace(fresh_state):
    configure()
    with create_app().test_client() as client:
        client.set_cookie("csrf_token", "unrelated-panel-cookie", domain="localhost")
        response = client.get("/login", base_url=BASE)
        assert response.status_code == 200
        assert CSRF_COOKIE_NAME == "wan_manager_csrf"
        token = client.get_cookie(CSRF_COOKIE_NAME, domain="localhost").value
        data = {"username":"admin","password":PASSWORD,"csrf_token":token}
        assert client.post("/login", base_url=BASE, headers={"Origin":"null"}, data=data).status_code == 403
        assert client.post("/login", base_url=BASE, headers={"Origin":"null","Sec-Fetch-Site":"cross-site"}, data=data).status_code == 403
        assert client.post("/login", base_url=BASE, headers={"Origin":"https://evil.example","Sec-Fetch-Site":"same-origin"}, data=data).status_code == 403
        assert client.post("/login", base_url=BASE, headers={"Origin":"null","Sec-Fetch-Site":"same-origin"}, data=data).status_code == 303
        assert client.get("/api/state", base_url=BASE).status_code == 200
