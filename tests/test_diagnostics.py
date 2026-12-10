from datetime import datetime, timedelta

from app.data import crud
from app.data.schemas import DiagnosticsPost
from .utils import get_session


def heartbeat(**metrics):
    body = {
        "device": "pi",
        "event": "heartbeat",
        "timestamp": datetime.now().isoformat(),
        "cpu_percent": 40.0,
        "cpu_temp_c": 60.0,
        "mem_used_percent": 30.0,
        "disk_used_percent": 20.0,
        "throttled": 0,
        "capture_fps": 10.0,
        "inference_ms": 70.0,
    }
    body.update(metrics)
    return body


def add_at(minutes_ago, **fields):
    """Store a message as if the server had received it `minutes_ago`."""
    db = get_session()
    crud.add_diagnostics(
        db,
        DiagnosticsPost(**heartbeat(**fields)),
        received_at=crud.utc_now() - timedelta(minutes=minutes_ago),
    )
    db.close()


def test_post_diagnostics_is_stored(client):
    response = client.post(
        "/diagnostics/",
        json=heartbeat(event="hello", version="1.2", details={"model": "bh_v4_320"}),
    )
    assert response.status_code == 200
    db = get_session()
    row = db.query(crud.models.PiDiagnostics).one()
    assert (row.device, row.event, row.version) == ("pi", "hello", "1.2")
    assert row.details == '{"model": "bh_v4_320"}'
    assert abs((crud.utc_now() - row.received_at).total_seconds()) < 5


def test_post_diagnostics_rejects_unknown_events_and_bad_values(client):
    assert client.post("/diagnostics/", json=heartbeat(event="party")).status_code == 422
    assert client.post("/diagnostics/", json=heartbeat(cpu_percent=150)).status_code == 422


def test_status_without_any_message_is_unknown(client):
    assert client.get("/diagnostics/status/").json() == {"device": None, "state": "unknown", "problems": []}


def test_status_ok_after_heartbeat(client):
    client.post("/diagnostics/", json=heartbeat(event="hello", version="1.2"))
    client.post("/diagnostics/", json=heartbeat())
    status = client.get("/diagnostics/status/").json()
    assert status["device"] == "pi"
    assert status["state"] == "ok"
    assert status["problems"] == []
    assert status["version"] == "1.2"
    assert status["metrics"]["cpu_temp_c"] == 60.0
    assert status["last_seen"].endswith("Z")


def test_status_warns_about_heat_current_throttling_and_full_disk(client):
    client.post("/diagnostics/", json=heartbeat(cpu_temp_c=83.0, throttled=0x4, disk_used_percent=95.0))
    status = client.get("/diagnostics/status/").json()
    assert status["state"] == "warning"
    texts = [p["text"] for p in status["problems"]]
    assert "CPU at 83 °C" in texts
    assert "Now: throttled" in texts
    assert "Disk 95% full" in texts


def test_throttling_since_boot_alone_is_not_a_problem(client):
    # 0xe0000: capped/throttled/soft limit happened since boot, not now
    client.post("/diagnostics/", json=heartbeat(throttled=0xE0000))
    assert client.get("/diagnostics/status/").json()["state"] == "ok"


def test_status_offline_after_silence(client):
    add_at(6)
    status = client.get("/diagnostics/status/").json()
    assert status["state"] == "offline"
    assert status["problems"][0]["level"] == "critical"


def test_status_stopped_after_goodbye(client):
    add_at(60)
    add_at(30, event="goodbye", message="SIGINT")
    assert client.get("/diagnostics/status/").json()["state"] == "stopped"


def test_recent_bottleneck_warns_and_old_one_does_not(client):
    add_at(20, event="bottleneck", message="detection behind camera")
    add_at(1)
    assert client.get("/diagnostics/status/").json()["state"] == "ok"
    add_at(0, event="bottleneck", message="queue full")
    status = client.get("/diagnostics/status/").json()
    assert status["state"] == "warning"
    assert status["problems"] == [{"level": "warning", "text": "Bottleneck: queue full"}]


def test_history_covers_the_requested_hours_without_errors_or_goodbyes(client):
    add_at(180, cpu_percent=10.0)
    add_at(60, cpu_percent=20.0)
    add_at(30, event="error", message="camera lost")
    add_at(10, cpu_percent=30.0)
    history = client.get("/diagnostics/history/?hours=2").json()
    assert [point["cpu_percent"] for point in history] == [20.0, 30.0]
    assert all(point["received_at"].endswith("Z") for point in history)


def test_history_is_thinned_to_the_point_limit(client, monkeypatch):
    monkeypatch.setattr("app.routes.diagnostics.HISTORY_MAX_POINTS", 10)
    for minute in range(35):
        add_at(35 - minute, cpu_percent=float(minute))
    history = client.get("/diagnostics/history/?hours=1").json()
    assert len(history) <= 10
    assert history[0]["cpu_percent"] == 0.0


def test_events_skip_heartbeats_newest_first(client):
    add_at(30, event="hello", version="1.2")
    add_at(20)
    add_at(10, event="bottleneck", message="slow")
    events = client.get("/diagnostics/events/").json()
    assert [e["event"] for e in events] == ["bottleneck", "hello"]


def test_devices_most_recent_first_and_status_per_device(client):
    add_at(10, device="old-pi")
    add_at(1, device="balcony")
    devices = client.get("/diagnostics/devices/").json()
    assert [d["device"] for d in devices] == ["balcony", "old-pi"]
    assert client.get("/diagnostics/status/").json()["device"] == "balcony"
    assert client.get("/diagnostics/status/?device=old-pi").json()["state"] == "offline"


def test_messages_older_than_retention_are_removed(client):
    add_at(91 * 24 * 60)
    add_at(1)
    db = get_session()
    assert db.query(crud.models.PiDiagnostics).count() == 1
