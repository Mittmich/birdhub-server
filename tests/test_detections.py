from datetime import datetime, timedelta
from app.data.crud import get_all_detections
from sqlalchemy import text
from .utils import get_session

def test_read_main(client):
    response = client.get("/")
    assert response.status_code == 200
    assert response.json() == {"message": "Welcome to Birdhub (test)!"}


def test_add_detection(client):
    response = client.post(
        "/detections/",
        json={
            "detections": [
                {
                    "detected_class": "pigeon",
                    "detection_timestamp": datetime(2021, 5, 1, 10, 12).strftime("%Y-%m-%dT%H:%M:%S"),
                    "confidence": 0.9,
                }
            ],
        },
    )
    assert response.status_code == 200
    assert response.json() == {"message": "Detections added successfully!"}
    # check whether the detection was added to the database
    db = get_session()
    detections = get_all_detections(db)
    assert len(detections) == 1
    assert detections[0].detected_class == "pigeon"
    assert detections[0].confidence == 0.9
    assert detections[0].detection_timestamp == datetime(2021, 5, 1, 10, 12)

def test_read_all_detections(client):
    # add 3 detections to database
    response = client.post(
        "/detections/",
        json={
            "detections": [
                {
                    "detected_class": "pigeon",
                    "detection_timestamp": "2021-01-01T00:00:00",
                    "confidence": 0.9,
                    "model_version": "v1",
                },
                {
                    "detected_class": "sparrow",
                    "detection_timestamp": "2021-02-01T01:00:00",
                    "confidence": 0.8,
                    "model_version": "v1",
                },
                {
                    "detected_class": "crow",
                    "detection_timestamp": "2021-03-01T02:00:00",
                    "confidence": 0.7,
                    "model_version": "v1",
                },
            ]
        },
    )
    # test read all detections
    response = client.get("/detections/")
    assert response.status_code == 200
    assert len(response.json()) == 3


def test_read_detections_time_range(client):
    # add 3 detections to database
    response = client.post(
        "/detections/",
        json={
            "detections": [
                {
                    "detected_class": "pigeon",
                    "detection_timestamp": "2021-01-01T12:00:00",
                    "confidence": 0.9,
                    "model_version": "v1",
                },
                {
                    "detected_class": "sparrow",
                    "detection_timestamp": "2021-02-01T13:00:00",
                    "confidence": 0.8,
                    "model_version": "v1",
                },
                {
                    "detected_class": "crow",
                    "detection_timestamp": "2021-02-01T14:00:00",
                    "confidence": 0.7,
                    "model_version": "v1",
                },
            ]
        },
    )
    # test read all detections
    response = client.get(
        "/detections/?start=2021-02-01T00:00:00&end=2021-03-01T03:00:00"
    )
    assert response.status_code == 200
    assert len(response.json()) == 2


def test_get_detection_stats(client, monkeypatch):
    # The stats count up to now; pin "now" to late evening so that today's
    # 12:00 detection is in the past whenever the test runs.
    today = datetime.now()
    late_evening = today.replace(hour=23, minute=0, second=0, microsecond=0)

    class FixedDatetime(datetime):
        @classmethod
        def now(cls, tz=None):
            return late_evening

    monkeypatch.setattr("app.routes.detections.datetime", FixedDatetime)
    # add 3 detections to database
    response = client.post(
        "/detections/",
        json={
            "detections": [
                {
                    "detected_class": "pigeon",
                    "detection_timestamp": today.strftime("%Y-%m-%dT12:00:00"),
                    "confidence": 0.9,
                    "model_version": "v1",
                },
                {
                    "detected_class": "sparrow",
                    "detection_timestamp": (today - timedelta(days=6)).strftime("%Y-%m-%dT12:00:00"),
                    "confidence": 0.8,
                    "model_version": "v1",
                },
                {
                    "detected_class": "crow",
                    "detection_timestamp": (today - timedelta(days=29)).strftime("%Y-%m-%dT12:00:00"),
                    "confidence": 0.7,
                    "model_version": "v1",
                },
                # nighttime detection that should be filtered out
                {
                    "detected_class": "owl",
                    "detection_timestamp": (today - timedelta(days=6)).strftime("%Y-%m-%dT22:00:00"),
                    "confidence": 0.6,
                    "model_version": "v1",
                },
            ]
        },
    )
    # test get detection stats
    response = client.get("/detections/stats/")
    assert response.status_code == 200
    assert response.json() == {
        "today": 1, "7_days": 2, "30_days": 3,
        # untracked detections days apart: one track each
        "tracks": {"today": 1, "7_days": 2, "30_days": 3},
        "occasions": {"today": 0, "7_days": 0, "30_days": 0},
    }

def test_get_detections_per_interval_days(client):
    """Get detections per interval"""
    # setup
    today = datetime.now()
    response = client.post(
        "/detections/",
        json={
            "detections": [
                {
                    "detected_class": "pigeon",
                    "detection_timestamp": today.strftime("%Y-%m-%dT12:00:00"),
                    "confidence": 0.9,
                    "model_version": "v1",
                },
                {
                    "detected_class": "sparrow",
                    "detection_timestamp": (today - timedelta(days=1)).strftime("%Y-%m-%dT12:00:00"),
                    "confidence": 0.8,
                    "model_version": "v1",
                },
                {
                    "detected_class": "crow",
                    "detection_timestamp": (today - timedelta(days=2)).strftime("%Y-%m-%dT12:00:00"),
                    "confidence": 0.7,
                    "model_version": "v1",
                },
            ]
        },
    )
    # test get detections per interval
    start_date = (today - timedelta(days=2)).strftime("%Y-%m-%dT12:00:00")
    end_date = today.strftime("%Y-%m-%dT12:00:00")
    response = client.get(f"/detections/aggregates/?start={start_date}&end={end_date}&interval=day")
    assert response.status_code == 200
    assert response.json() == [
        {"timestamp": (today - timedelta(days=2)).strftime("%Y-%m-%d"), "count": 1},
        {"timestamp": (today - timedelta(days=1)).strftime("%Y-%m-%d"), "count": 1},
        {"timestamp": today.strftime("%Y-%m-%d"), "count": 1},
    ]

def test_detections_per_interval_months(client):
    """Get detections per interval"""
    # setup
    today = datetime.now()
    response = client.post(
        "/detections/",
        json={
            "detections": [
                {
                    "detected_class": "pigeon",
                    "detection_timestamp": today.strftime("%Y-%m-%dT12:00:00"),
                    "confidence": 0.9,
                    "model_version": "v1",
                },
                {
                    "detected_class": "sparrow",
                    "detection_timestamp": (today - timedelta(days=30)).strftime("%Y-%m-%dT12:00:00"),
                    "confidence": 0.8,
                    "model_version": "v1",
                },
                {
                    "detected_class": "crow",
                    "detection_timestamp": (today - timedelta(days=60)).strftime("%Y-%m-%dT12:00:00"),
                    "confidence": 0.7,
                    "model_version": "v1",
                },
            ]
        },
    )
    # test get detections per interval
    start_date = (today - timedelta(days=60)).strftime("%Y-%m-%dT12:00:00")
    end_date = today.strftime("%Y-%m-%dT12:00:00")
    response = client.get(f"/detections/aggregates/?start={start_date}&end={end_date}&interval=month")
    assert response.status_code == 200
    assert response.json() == [
        {"timestamp": (today - timedelta(days=60)).strftime("%Y-%m"), "count": 1},
        {"timestamp": (today - timedelta(days=30)).strftime("%Y-%m"), "count": 1},
        {"timestamp": today.strftime("%Y-%m"), "count": 1},
    ]

def test_track_start_times_counts_tracks_and_runs_of_untracked_detections():
    from types import SimpleNamespace
    from app.data.crud import track_start_times

    t0 = datetime(2026, 12, 15, 11, 40, 0)

    def det(seconds, cls="Crow", uuid=None):
        return SimpleNamespace(detection_timestamp=t0 + timedelta(seconds=seconds), detected_class=cls,
                               track_uuid=uuid)

    detections = [
        # one track, many detections
        det(0, uuid="a"), det(0.1, uuid="a"), det(9, uuid="a"),
        # a second bird at the same time
        det(1, cls="Pigeon", uuid="b"),
        # untracked: a run of crow detections with gaps up to 30 s...
        det(100), det(110), det(139),
        # ...a new run after a longer gap, and a pigeon in between
        det(200), det(120, cls="Pigeon"),
    ]
    assert track_start_times(detections) == [
        t0, t0 + timedelta(seconds=1), t0 + timedelta(seconds=100), t0 + timedelta(seconds=120),
        t0 + timedelta(seconds=200)]


def test_stats_and_aggregates_count_tracks_and_occasions(client, tmp_upload_folder, monkeypatch):
    from .test_review import motion, upload

    today = datetime.now()
    late_evening = today.replace(hour=23, minute=0, second=0, microsecond=0)

    class FixedDatetime(datetime):
        @classmethod
        def now(cls, tz=None):
            return late_evening

    monkeypatch.setattr("app.routes.detections.datetime", FixedDatetime)
    day = today.strftime("%Y-%m-%d")
    # Two birds: three detections of one track, one of another.
    detections = [
        {"detected_class": "Crow", "detection_timestamp": f"{day}T12:00:0{i}", "confidence": 0.8, "track_uuid": "a"}
        for i in range(3)
    ] + [{"detected_class": "Pigeon", "detection_timestamp": f"{day}T12:05:00", "confidence": 0.7, "track_uuid": "b"}]
    assert client.post("/detections/", json={"detections": detections}).status_code == 200
    # One recording with the sound, one without.
    upload(client, f"{day}T12:00:00", **motion(predicted=True, longest=6, effector_actions=2))
    upload(client, f"{day}T12:05:00", **motion(longest=2))

    stats = client.get("/detections/stats/").json()
    assert stats["today"] == 4
    assert stats["tracks"]["today"] == 2
    assert stats["occasions"] == {"today": 1, "7_days": 1, "30_days": 1}

    query = f"start={day}T00:00:00&end={day}T23:00:00&interval=day"
    for count, expected in (("tracks", 2), ("occasions", 1), ("detections", 4)):
        response = client.get(f"/detections/aggregates/?{query}&count={count}")
        assert response.status_code == 200
        assert response.json() == [{"timestamp": day, "count": expected}]
    assert client.get(f"/detections/aggregates/?{query}&count=birds").status_code == 422
    # The track id is stored and returned.
    stored = client.get(f"/detections/?start={day}T00:00:00&end={day}T23:00:00").json()
    assert sorted({d["track_uuid"] for d in stored}) == ["a", "b"]
