import datetime
import json
import os

import pytest

from app.data import performance

VIDEO = os.path.join("tests", "testfiles", "test_video.mp4")


def upload(client, start="2026-12-12T10:00:00", **summary):
    data = {"recording_timestamp": start, "recording_end_timestamp": start.replace(":00:00", ":00:30")}
    if summary:
        data["review_meta"] = json.dumps(summary)
    with open(VIDEO, "rb") as f:
        response = client.post("/recordings/", files={"file": ("x.mp4", f, "video/mp4")}, data=data)
    assert response.status_code == 200
    return response.json()["id"]


def motion(predicted=False, longest=0, **extra):
    return {"trigger": "motion", "predicted_positive": predicted, "longest_target_track": longest,
            "minimum_detections": 5, "model": "bh_v5_320n.onnx", "version": "abc", "device": "pi",
            "tracks": [], "longest_tracks": {"Pigeon": longest} if longest else {}, **extra}


def label(client, recording_id, value, notes=None):
    return client.put(f"/review/recordings/{recording_id}", json={"label": value, "notes": notes})


def test_upload_stores_the_prediction(client, tmp_upload_folder):
    recording_id = upload(client, **motion(predicted=True, longest=7, predicted_class="Pigeon", effector_actions=1))
    item = client.get(f"/review/recordings/{recording_id}").json()
    assert item["source"] == "review"
    assert item["video"].startswith("/uploads/") and item["video"].endswith(".mp4")
    assert item["prediction"]["predicted_positive"] is True
    assert item["prediction"]["predicted_class"] == "Pigeon"
    assert item["prediction"]["longest_target_track"] == 7
    assert item["prediction"]["longest_tracks"] == {"Pigeon": 7}
    assert item["review"] is None and item["outcome"] is None


def test_upload_without_summary_is_legacy(client, tmp_upload_folder):
    recording_id = upload(client)
    item = client.get(f"/review/recordings/{recording_id}").json()
    assert item["source"] == "legacy" and item["prediction"] is None


def test_upload_with_broken_summary_still_keeps_the_video(client, tmp_upload_folder):
    with open(VIDEO, "rb") as f:
        response = client.post("/recordings/", files={"file": ("x.mp4", f, "video/mp4")}, data={
            "recording_timestamp": "2026-12-12T10:00:00", "recording_end_timestamp": "2026-12-12T10:00:30",
            "review_meta": "{not json"})
    assert response.status_code == 200
    item = client.get(f"/review/recordings/{response.json()['id']}").json()
    assert item["prediction"]["predicted_positive"] is None


def test_queue_label_and_relabel(client, tmp_upload_folder):
    first = upload(client, "2026-12-12T09:00:00", **motion())
    second = upload(client, "2026-12-12T10:00:00", **motion(predicted=True, longest=6))
    upload(client, "2026-12-12T08:00:00")  # legacy
    queue = client.get("/review/recordings").json()
    assert [item["id"] for item in queue["items"]] == [first, second]  # oldest first, review mode only

    response = label(client, first, "landed", "sat on the railing")
    assert response.status_code == 200
    assert response.json()["outcome"] == "fn"
    assert response.json()["review"]["notes"] == "sat on the railing"
    assert [item["id"] for item in client.get("/review/recordings").json()["items"]] == [second]

    assert label(client, first, "no_bird").json()["outcome"] == "tn"
    reviewed = client.get("/review/recordings?status=reviewed").json()
    assert reviewed["total"] == 1 and reviewed["items"][0]["review"]["label"] == "no_bird"

    assert client.get("/review/summary").json() == {
        "review": {"unreviewed": 1, "reviewed": 1}, "legacy": {"unreviewed": 1, "reviewed": 0}}

    assert client.delete(f"/review/recordings/{first}").status_code == 200
    assert client.delete(f"/review/recordings/{first}").status_code == 404
    assert client.get("/review/recordings").json()["total"] == 2


def test_filters_by_outcome(client, tmp_upload_folder):
    a = upload(client, "2026-12-12T09:00:00", **motion(predicted=True, longest=6))
    b = upload(client, "2026-12-12T10:00:00", **motion())
    label(client, a, "no_bird")
    label(client, b, "landed")
    assert [i["id"] for i in client.get("/review/recordings?status=all&outcome=fp").json()["items"]] == [a]
    assert [i["id"] for i in client.get("/review/recordings?status=all&outcome=fn").json()["items"]] == [b]
    assert client.get("/review/recordings?outcome=nope").status_code == 422


def test_rejects_unknown_labels_and_recordings(client, tmp_upload_folder):
    recording_id = upload(client, **motion())
    assert label(client, recording_id, "maybe").status_code == 422
    assert label(client, 9999, "landed").status_code == 404


def test_performance_endpoint(client, tmp_upload_folder):
    cases = [
        ("09", motion(predicted=True, longest=6), "landed"),      # tp
        ("10", motion(predicted=False, longest=3), "landed"),     # fn, too short
        ("11", motion(predicted=False), "landed"),                # fn, not seen
        ("12", motion(predicted=True, longest=5), "no_bird"),     # fp
        ("13", motion(), "no_bird"),                              # tn
        ("14", motion(), "other_bird"),                           # tn
        ("15", motion(predicted=True, longest=5), "passing"),     # passing_triggered
        ("16", motion(), "unsure"),
        ("17", motion(), None),                                   # unreviewed
    ]
    for hour, summary, value in cases:
        recording_id = upload(client, f"2026-12-12T{hour}:00:00", **summary)
        if value:
            label(client, recording_id, value)
    legacy = upload(client, "2026-07-01T10:00:00")
    label(client, legacy, "landed")

    result = client.get("/performance/").json()
    assert result["counts"] == {"tp": 1, "fp": 1, "fn": 2, "tn": 2,
                                "passing_triggered": 1, "passing_quiet": 0, "unsure": 1}
    assert result["unreviewed"] == 1
    assert result["recall"]["value"] == pytest.approx(1 / 3)
    assert result["fpr"]["value"] == pytest.approx(1 / 3)
    assert result["precision"]["value"] == pytest.approx(0.5)
    assert result["false_alarms_per_day"] == {"value": 1.0, "fp": 1, "days": 1}
    assert result["misses"] == {"not_seen": 1, "seen_as_other_bird": 0, "too_short": 1}
    assert result["current_minimum_detections"] == 5
    by_k = {row["k"]: row for row in result["sweep"]}
    assert by_k[5]["counts"]["tp"] == 1
    assert by_k[3]["counts"]["tp"] == 2          # the short track would have counted
    assert by_k[7]["counts"]["fp"] == 0
    assert result["legacy"]["tp"] == 1
    assert result["models"] == ["bh_v5_320n.onnx"]
    assert client.get("/performance/?model=other").json()["reviewed"] == 0


def test_outcome_and_wilson():
    assert performance.outcome("landed", True) == "tp"
    assert performance.outcome("passing", False) == "passing_quiet"
    assert performance.outcome("other_bird", True) == "fp"
    assert performance.outcome(None, True) is None
    interval = performance.wilson(8, 10)
    assert interval["low"] < 0.8 < interval["high"]
    assert interval["low"] == pytest.approx(0.490, abs=0.002)
    assert performance.wilson(0, 0)["value"] is None


def test_weekly_and_seen_as_other_bird():
    day = datetime.datetime(2026, 12, 7, 10)
    rows = [
        {"recording_timestamp": day, "label": "landed", "predicted_positive": False,
         "longest_target_track": 0, "minimum_detections": 5, "model": "m", "longest_tracks": {"Sparrow": 4}},
        {"recording_timestamp": day + datetime.timedelta(days=7), "label": "landed", "predicted_positive": True,
         "longest_target_track": 8, "minimum_detections": 5, "model": "m", "longest_tracks": {"Pigeon": 8}},
    ]
    result = performance.compute(rows)
    assert result["misses"]["seen_as_other_bird"] == 1
    assert [week["week_start"] for week in result["weekly"]] == ["2026-12-07", "2026-12-14"]
    assert result["legacy"] is None


def test_recordings_have_a_kind(client, tmp_upload_folder):
    legacy_sound = upload(client, "2026-12-12T08:00:00")
    legacy_quiet = upload(client, "2026-12-12T09:00:00")
    motion_only = upload(client, "2026-12-12T10:00:00", **motion(longest=2))
    bird_quiet = upload(client, "2026-12-12T11:00:00",
                        **motion(tracks=[{"class": "Sparrow", "detections": 6, "confidence": 0.7}]))
    review_sound = upload(client, "2026-12-12T12:00:00", **motion(predicted=True, longest=6, effector_actions=1))
    # Old recordings: a pigeon detected 3 s before the stored start, or only a sparrow.
    old_pigeon = upload(client, "2026-07-01T10:00:00")
    old_sparrow = upload(client, "2026-07-01T11:00:00")
    for cls, ts in (("Pigeon", "2026-07-01T09:59:57"), ("Sparrow", "2026-07-01T10:59:57")):
        assert client.post("/detections/", json={"detections": [
            {"detected_class": cls, "detection_timestamp": ts, "confidence": 0.8}]}).status_code == 200
    # The sound for the first recording, as pigeonator posts it.
    response = client.post("/effectorAction/", json={
        "action": "effect_activated", "action_metadata": "{}",
        "detection_timestamp": "2026-12-12T08:00:04", "action_timestamp": "2026-12-12T08:00:05"})
    assert response.status_code == 200

    kinds = {r["id"]: r["kind"] for r in client.get("/recordings/").json()}
    assert kinds == {legacy_sound: "sound", legacy_quiet: "bird", motion_only: "motion",
                     bird_quiet: "bird", review_sound: "sound", old_pigeon: "sound", old_sparrow: "bird"}
    assert sorted(r["id"] for r in client.get("/recordings/?kind=sound").json()) == [
        legacy_sound, review_sound, old_pigeon]
    assert sorted(r["id"] for r in client.get("/recordings/?kind=bird,motion").json()) == [
        legacy_quiet, motion_only, bird_quiet, old_sparrow]
    assert client.get("/recordings/?kind=loud").status_code == 422
