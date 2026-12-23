import base64
import json

from werkzeug.security import generate_password_hash

from web import config
from web.app import create_app
from web.middleware.rate_limit import reset_for_tests
from web.middleware.csrf import CSRF_COOKIE_NAME, CSRF_HEADER_NAME


def _auth(password="synthetic-panel-password"):
    value = base64.b64encode(f"admin:{password}".encode()).decode()
    return {"Authorization": f"Basic {value}"}


def test_default_app_is_locked_until_credentials_exist(fixtures_dir):
    with create_app().test_client() as client:
        for path in ("/", "/api/state", "/api/history", "/health"):
            assert client.get(path).status_code == 503


def test_protected_dashboard_and_mode(fresh_state):
    reset_for_tests()
    config.AUTH_FILE.write_text(json.dumps({
        "username": "admin", "password_hash": generate_password_hash("synthetic-panel-password"),
    }))
    with create_app().test_client() as client:
        assert client.get("/").status_code == 302
        assert client.get("/api/state", headers=_auth("bad")).status_code == 401
        assert client.get("/api/state", headers=_auth()).status_code == 200
        assert client.post("/api/mode/backup", headers=_auth()).status_code == 403
        token = client.get_cookie(CSRF_COOKIE_NAME).value
        headers = {**_auth(), CSRF_HEADER_NAME: token, "Origin": "http://localhost"}
        resp = client.post("/api/mode/backup", headers=headers)
        assert resp.status_code == 202
        assert json.loads(config.MANUAL_ACTION_FILE.read_text())["action"] == "select_backup"
        assert client.post("/api/mode/arbitrary", headers=headers).status_code == 400
        config.QUOTA_HARD_BLOCK_FILE.touch()
        assert client.post("/api/mode/backup", headers=headers).status_code == 409


def test_live_mode_and_route_are_distinct(client, fresh_state):
    config.WAN_MODE_FILE.write_text("primary\n")
    (config.STATE_DIR / "actual_wan").write_text("backup\n")
    data = client.get("/api/state").get_json()
    assert data["selection_mode"] == "primary"
    assert data["actual_wan"] == "backup"
    html = client.get("/api/state-html").get_data(as_text=True)
    assert "ожидается переключение" in html


def test_collector_schema_has_scores_and_counters(client, fresh_state):
    state = json.loads(config.CONNECTION_METRICS_FILE.read_text())
    del state["scores"]
    state["primary_score"], state["backup_score"] = 91, 87
    state["counters"] = {"primary": {"failures": 1}, "backup": {"recoveries": 5}}
    config.CONNECTION_METRICS_FILE.write_text(json.dumps(state))
    data = client.get("/api/state").get_json()
    assert data["interfaces"]["eth0"]["score"] == 91
    assert data["interfaces"]["eth0"]["failures"] == 1
    assert data["interfaces"]["lte0"]["recoveries"] == 5


def test_history_unavailable_is_not_empty_success(client):
    assert client.get("/api/history").status_code == 503

def test_russian_dashboard_and_state_updates(client, fresh_state):
    page = client.get("/").get_data(as_text=True)
    for label in ('lang="ru"', "Режим подключения", "Настройки", "Журнал событий",
                  "Диагностика", "Активный интернет-канал", "Задержка", "Автоматический"):
        assert label in page
    assert "dashboard.js?v=ru1" in page
    for label in ("Connection mode", "Active WAN route", "Event History", "Manual Failback"):
        assert label not in page
    state = client.get("/api/state-html").get_data(as_text=True)
    assert "Актуально" in state
    assert state.count("Режим:") == 1
    assert client.get("/api/state").get_json()["actual_wan"] == "primary"

def test_russian_missing_state(client):
    config.CONNECTION_METRICS_FILE.unlink()
    config.WAN_QUALITY_PROM_FILE.unlink()
    state = client.get("/api/state-html").get_data(as_text=True)
    assert "Мониторинг не активен" in state
    assert "Нет данных" in state
    assert "1000000000000" not in state
