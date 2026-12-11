import json
import threading
import time

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.routes import live

JPEG = b"\xff\xd8\xff\xe0" + b"\0" * 100 + b"\xff\xd9"


@pytest.fixture
def client():
    live.hub = live.LiveHub()
    # One event loop for all requests, as in the server.
    with TestClient(app) as test_client:
        yield test_client


def post_frame(client, x=1, jpeg=JPEG):
    meta = {"device": "pi", "timestamp_ms": x, "width": 640, "height": 480,
            "boxes": [{"label": "Pigeon", "confidence": 0.9, "x": x, "y": 2, "w": 30, "h": 20}]}
    return client.post("/live/frame", data={"meta": json.dumps(meta)},
                       files={"frame": ("frame.jpg", jpeg, "image/jpeg")})


def receive_frame(socket):
    while True:
        message = json.loads(socket.receive_text())
        if message["type"] == "frame":
            return message, socket.receive_bytes()


def test_nobody_watching(client):
    assert client.get("/live/wait?timeout=0").json() == {"watching": False}
    started = time.monotonic()
    assert client.get("/live/wait?timeout=0.3").json() == {"watching": False}
    assert time.monotonic() - started >= 0.25
    # Frames sent anyway are accepted, and the reply says to stop.
    assert post_frame(client).json() == {"watching": False}


def test_a_viewer_releases_the_waiting_request(client):
    answers = []
    waiting = threading.Thread(target=lambda: answers.append(
        (client.get("/live/wait?timeout=10").json(), time.monotonic())))
    waiting.start()
    time.sleep(0.3)
    with client.websocket_connect("/live/ws"):
        opened = time.monotonic()
        waiting.join(5)
        assert answers and answers[0][0] == {"watching": True}
        assert answers[0][1] - opened < 1
        assert client.get("/live/wait?timeout=10").json() == {"watching": True}
    time.sleep(0.2)
    assert client.get("/live/wait?timeout=0").json() == {"watching": False}


def test_viewers_get_each_new_frame(client):
    with client.websocket_connect("/live/ws") as socket:
        assert post_frame(client, x=5).json() == {"watching": True}
        message, jpeg = receive_frame(socket)
        assert jpeg == JPEG
        assert message["seq"] == 1
        assert message["meta"]["boxes"][0]["x"] == 5
        post_frame(client, x=6)
        message, _ = receive_frame(socket)
        assert message["seq"] == 2


def test_a_new_viewer_sees_the_latest_frame_at_once(client):
    post_frame(client, x=7)
    with client.websocket_connect("/live/ws") as socket:
        message, jpeg = receive_frame(socket)
        assert message["meta"]["boxes"][0]["x"] == 7
        assert jpeg == JPEG


def test_a_new_viewer_does_not_get_an_old_frame(client, monkeypatch):
    post_frame(client, x=7)
    monkeypatch.setattr(live, "FRESH_SECONDS", 0)
    with client.websocket_connect("/live/ws") as socket:
        post_frame(client, x=9)
        message, _ = receive_frame(socket)
        assert message["meta"]["boxes"][0]["x"] == 9


def test_two_viewers_share_the_frames(client):
    with client.websocket_connect("/live/ws") as first, client.websocket_connect("/live/ws") as second:
        post_frame(client, x=8)
        assert receive_frame(first)[0]["seq"] == receive_frame(second)[0]["seq"] == 1
        second.close()
        time.sleep(0.2)
        assert client.get("/live/wait?timeout=0").json() == {"watching": True}


def test_bad_frames_are_refused(client):
    assert post_frame(client, jpeg=b"not a jpeg").status_code == 400
    assert client.post("/live/frame", data={"meta": "{"},
                       files={"frame": ("f.jpg", JPEG, "image/jpeg")}).status_code == 400
    big = b"\xff\xd8" + b"\0" * (live.MAX_FRAME_BYTES + 10)
    assert post_frame(client, jpeg=big).status_code == 413
