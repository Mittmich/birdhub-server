from fastapi.logger import logger
import datetime
import json
from sqlalchemy.orm import Session
from sqlalchemy.sql import func, cast
from sqlalchemy import Integer
from . import models, schemas


def get_all_effector_actions(db: Session):
    return db.query(models.EffectorAction).all()


def add_effector_action(db: Session, effector_action: schemas.EffectorActionPost):
    # check whether a detection with the same timestamp exists
    db_detection = (
        db.query(models.Detection)
        .filter(
            models.Detection.detection_timestamp == effector_action.detection_timestamp
        )
        .first()
    )
    if not db_detection:
        logger.error(
            f"No detection found with timestamp {effector_action.detection_timestamp}"
        )
        detection_id = None
    else:
        detection_id = db_detection.id
    # add effector action to db
    db_effector_action = models.EffectorAction(
        action=effector_action.action,
        action_metadata=effector_action.action_metadata,
        detection_timestamp=effector_action.detection_timestamp,
        action_timestamp=effector_action.action_timestamp,
        detection_id=detection_id,
    )
    db.add(db_effector_action)
    db.commit()
    return db_effector_action


def get_recordings(
    db: Session, start_time: datetime.datetime, end_time: datetime.datetime
):
    return (
        db.query(models.Recording)
        .filter(models.Recording.recording_timestamp >= start_time)
        .filter(models.Recording.recording_timestamp <= end_time)
        .order_by(models.Recording.recording_timestamp.desc())
        .all()
    )


RECORDING_KINDS = ("sound", "bird", "motion")
# The old Python pigeonator's sound reports never reached the database (it sent
# action_metadata as an object; the schema wants a string). It played the sound
# for every detection of these classes (apart from a cooldown), so for
# recordings without a sound report such a detection stands in for it.
SOUND_CLASSES = {"pigeon", "crow"}
# It stored a recording's start 2-4 s after the detection that started it.
DETECTION_LEAD = datetime.timedelta(seconds=10)
SLACK = datetime.timedelta(seconds=1)


def _any_within(times, start, end) -> bool:
    from bisect import bisect_left

    i = bisect_left(times, start)
    return i < len(times) and times[i] <= end


def _recording_kind(recording, prediction, sound_times, target_detection_times) -> str:
    """sound: the sound played; bird: a bird was confirmed, no sound;
    motion: review mode recorded motion without a confirmed bird."""
    start = recording.recording_timestamp
    end = recording.recording_end_timestamp or start
    if (prediction is not None and (prediction.effector_actions or 0) > 0) or _any_within(
            sound_times, start - SLACK, end + SLACK):
        return "sound"
    if prediction is None:
        # From before review mode: recorded because of a detection.
        if _any_within(target_detection_times, start - DETECTION_LEAD, end + SLACK):
            return "sound"
        return "bird"
    try:
        summary = json.loads(prediction.raw or "{}")
    except ValueError:
        summary = {}
    if prediction.predicted_positive or (isinstance(summary, dict) and summary.get("tracks")):
        return "bird"
    return "motion"


def get_recordings_with_kind(db: Session, start_time: datetime.datetime, end_time: datetime.datetime):
    """Recordings, newest first, each with its kind (see _recording_kind)."""
    rows = (
        db.query(models.Recording, models.RecordingPrediction)
        .outerjoin(models.RecordingPrediction, models.RecordingPrediction.recording_id == models.Recording.id)
        .filter(models.Recording.recording_timestamp >= start_time)
        .filter(models.Recording.recording_timestamp <= end_time)
        .order_by(models.Recording.recording_timestamp.desc())
        .all()
    )
    if not rows:
        return []
    first = min(r.recording_timestamp for r, _ in rows) - datetime.timedelta(seconds=1)
    last = max((r.recording_end_timestamp or r.recording_timestamp) for r, _ in rows) + datetime.timedelta(seconds=1)
    sound_times = sorted(
        t for (t,) in db.query(models.EffectorAction.action_timestamp)
        .filter(models.EffectorAction.action_timestamp >= first)
        .filter(models.EffectorAction.action_timestamp <= last)
        .all() if t is not None
    )
    target_detection_times = sorted(
        t for (t, cls) in db.query(models.Detection.detection_timestamp, models.Detection.detected_class)
        .filter(models.Detection.detection_timestamp >= first - DETECTION_LEAD)
        .filter(models.Detection.detection_timestamp <= last)
        .all() if t is not None and (cls or "").lower() in SOUND_CLASSES
    )
    return [
        {
            "id": recording.id,
            "recording_timestamp": recording.recording_timestamp,
            "recording_end_timestamp": recording.recording_end_timestamp,
            "recording_file_path": recording.recording_file_path,
            "kind": _recording_kind(recording, prediction, sound_times, target_detection_times),
        }
        for recording, prediction in rows
    ]


def get_all_recordings(db: Session):
    return db.query(models.Recording).all()


def add_recording(
    db: Session, recording: schemas.RecordingPost, recording_file_path: str
):
    db_recording = models.Recording(
        recording_timestamp=recording.recording_timestamp,
        recording_end_timestamp=recording.recording_end_timestamp,
        recording_file_path=recording_file_path,
    )
    db.add(db_recording)
    db.commit()
    return db_recording


def add_detections(db: Session, detections: list[schemas.SingleDetectionPost]):
    """Detections can be added in bulk as they often occur together."""
    created_detections = []

    for detection in detections:
        db_detection = models.Detection(
            detected_class=detection.detected_class,
            detection_timestamp=detection.detection_timestamp,
            confidence=detection.confidence,
            track_uuid=detection.track_uuid,
        )

        db.add(db_detection)

        created_detections.append(db_detection)

    db.commit()

    return created_detections


def get_detections_time_range(db: Session, start_time: str, end_time: str):
    return (
        db.query(models.Detection)
        .join(
            models.SunsetSunrise,
            (
                models.SunsetSunrise.month
            == cast(func.strftime("%m", models.Detection.detection_timestamp), Integer)
            )
            & 
            ( models.SunsetSunrise.day
            == cast(func.strftime("%d", models.Detection.detection_timestamp), Integer)
            ),
        )
        # compare sunrise hour and minute with detection timestamp
        .filter(
            func.strftime("%H:%M", models.Detection.detection_timestamp) >= func.strftime("%H:%M", models.SunsetSunrise.sunrise)
        )
        # compare sunset hour and minute with detection timestamp
        .filter(
            func.strftime("%H:%M", models.Detection.detection_timestamp) <= func.strftime("%H:%M", models.SunsetSunrise.sunset)
        )
        .filter(models.Detection.detection_timestamp >= start_time)
        .filter(models.Detection.detection_timestamp <= end_time)
        .all()
    )


def _get_date_format_string(interval: str):
    if interval == "day":
        return "%Y-%m-%d"
    elif interval == "week":
        return "%Y-%W"
    elif interval == "month":
        return "%Y-%m"
    elif interval == "year":
        return "%Y"
    else:
        raise ValueError(f"Unsupported interval: {interval}")


# get detections per day in date range
def aggregate_detections_per_interval(
    db: Session, start_time: str, end_time: str, interval: str
):
    return (
        db.query(
            func.strftime(
                _get_date_format_string(interval), models.Detection.detection_timestamp
            ).label(interval),
            func.count(models.Detection.id).label("count"),
        )
        # use sunrise sunset table to filter out night time detections for the specific date
        .join(
            models.SunsetSunrise,
            (
                models.SunsetSunrise.month
            == cast(func.strftime("%m", models.Detection.detection_timestamp), Integer)
            )
            & 
            ( models.SunsetSunrise.day
            == cast(func.strftime("%d", models.Detection.detection_timestamp), Integer)
            ),
        )
        # compare sunrise hour and minute with detection timestamp
        .filter(
            func.strftime("%H:%M", models.Detection.detection_timestamp) >= func.strftime("%H:%M", models.SunsetSunrise.sunrise)
        )
        # compare sunset hour and minute with detection timestamp
        .filter(
            func.strftime("%H:%M", models.Detection.detection_timestamp) <= func.strftime("%H:%M", models.SunsetSunrise.sunset)
        )
        .filter(models.Detection.detection_timestamp >= start_time)
        .filter(models.Detection.detection_timestamp <= end_time)
        .group_by(
            func.strftime(
                _get_date_format_string(interval), models.Detection.detection_timestamp
            )
        )
        .all()
    )



# Detections sent before pigeonator reported tracks have no track_uuid: a run
# of detections of one class without a longer gap than this counts as one
# track (pigeonator then sent consensus detections about every 0.1 s).
LEGACY_TRACK_GAP = datetime.timedelta(seconds=30)
COUNTS = ("detections", "tracks", "occasions")


def track_start_times(detections) -> list[datetime.datetime]:
    """When each track starts, oldest first: one per track_uuid, and one per
    run of untracked detections of a class (see LEGACY_TRACK_GAP)."""
    starts = []
    seen_uuids = set()
    last_untracked = {}
    for detection in sorted(detections, key=lambda d: d.detection_timestamp):
        timestamp = detection.detection_timestamp
        if detection.track_uuid:
            if detection.track_uuid not in seen_uuids:
                seen_uuids.add(detection.track_uuid)
                starts.append(timestamp)
            continue
        cls = (detection.detected_class or "").lower()
        previous = last_untracked.get(cls)
        if previous is None or timestamp - previous > LEGACY_TRACK_GAP:
            starts.append(timestamp)
        last_untracked[cls] = timestamp
    return starts


def occasion_times(db: Session, start_time, end_time) -> list[datetime.datetime]:
    """Start of each recording in which the sound played, oldest first."""
    return sorted(
        r["recording_timestamp"]
        for r in get_recordings_with_kind(db, start_time, end_time)
        if r["kind"] == "sound"
    )


def count_times(db: Session, count: str, start_time, end_time) -> list[datetime.datetime]:
    """One timestamp per counted thing: detection, track (daytime, as the
    detections) or occasion (a recording with the sound)."""
    if count == "occasions":
        return occasion_times(db, start_time, end_time)
    detections = get_detections_time_range(db, start_time, end_time)
    if count == "tracks":
        return track_start_times(detections)
    return sorted(d.detection_timestamp for d in detections)


def aggregate_per_interval(db: Session, count: str, start_time, end_time, interval: str):
    """(period, count) for each period with something in it, oldest first."""
    if count == "detections":
        return aggregate_detections_per_interval(db, start_time, end_time, interval)
    date_format = _get_date_format_string(interval)
    counts = {}
    for timestamp in count_times(db, count, start_time, end_time):
        period = timestamp.strftime(date_format)
        counts[period] = counts.get(period, 0) + 1
    return sorted(counts.items())

def get_all_detections(db: Session):
    return db.query(models.Detection).all()


# --- Pi diagnostics -----------------------------------------------------------

DIAGNOSTICS_RETENTION = datetime.timedelta(days=90)
DIAGNOSTICS_METRICS = (
    "uptime_s",
    "cpu_percent",
    "load_1m",
    "cpu_temp_c",
    "mem_used_percent",
    "disk_used_percent",
    "throttled",
    "capture_fps",
    "inference_ms",
    "dropped_frames",
)


def utc_now() -> datetime.datetime:
    """Naive UTC, as stored in pi_diagnostics.received_at."""
    return datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None)


def add_diagnostics(db: Session, diagnostics: schemas.DiagnosticsPost, received_at=None):
    received_at = received_at or utc_now()
    data = diagnostics.model_dump()
    details = data.pop("details")
    row = models.PiDiagnostics(
        **data,
        received_at=received_at,
        details=json.dumps(details) if details is not None else None,
    )
    db.add(row)
    # Keep the table bounded: about 130k rows per device at one heartbeat a minute.
    db.query(models.PiDiagnostics).filter(
        models.PiDiagnostics.received_at < received_at - DIAGNOSTICS_RETENTION
    ).delete(synchronize_session=False)
    db.commit()
    return row


def get_diagnostics_devices(db: Session):
    """Devices with their last message time, most recently seen first."""
    last_seen = func.max(models.PiDiagnostics.received_at)
    return (
        db.query(models.PiDiagnostics.device, last_seen)
        .group_by(models.PiDiagnostics.device)
        .order_by(last_seen.desc())
        .all()
    )


def get_latest_diagnostics(db: Session, device: str, events=None):
    query = db.query(models.PiDiagnostics).filter(models.PiDiagnostics.device == device)
    if events is not None:
        query = query.filter(models.PiDiagnostics.event.in_(events))
    return query.order_by(models.PiDiagnostics.received_at.desc(), models.PiDiagnostics.id.desc()).first()


def get_diagnostics_since(db: Session, device: str, since: datetime.datetime, events=None):
    query = db.query(models.PiDiagnostics).filter(
        models.PiDiagnostics.device == device,
        models.PiDiagnostics.received_at >= since,
    )
    if events is not None:
        query = query.filter(models.PiDiagnostics.event.in_(events))
    return query.order_by(models.PiDiagnostics.received_at, models.PiDiagnostics.id).all()


def get_diagnostics_events(db: Session, device: str, limit: int):
    """The latest messages other than heartbeats, newest first."""
    return (
        db.query(models.PiDiagnostics)
        .filter(
            models.PiDiagnostics.device == device,
            models.PiDiagnostics.event != "heartbeat",
        )
        .order_by(models.PiDiagnostics.received_at.desc(), models.PiDiagnostics.id.desc())
        .limit(limit)
        .all()
    )


# --- Review -------------------------------------------------------------------


def _optional_int(value):
    try:
        return int(value) if value is not None else None
    except (TypeError, ValueError):
        return None


def add_prediction(db: Session, recording_id: int, review_meta: str):
    """Store pigeonator's review summary for a recording; bad JSON is kept raw."""
    try:
        summary = json.loads(review_meta)
        if not isinstance(summary, dict):
            raise ValueError("not an object")
    except ValueError:
        logger.warning("review_meta is not a JSON object; storing it raw")
        summary = {}
    prediction = models.RecordingPrediction(
        recording_id=recording_id,
        trigger=summary.get("trigger"),
        predicted_positive=bool(summary["predicted_positive"]) if "predicted_positive" in summary else None,
        predicted_class=summary.get("predicted_class"),
        longest_target_track=_optional_int(summary.get("longest_target_track")),
        minimum_detections=_optional_int(summary.get("minimum_detections")),
        effector_actions=_optional_int(summary.get("effector_actions")),
        truncated=bool(summary.get("truncated")) if "truncated" in summary else None,
        model=summary.get("model"),
        version=summary.get("version"),
        device=summary.get("device"),
        raw=review_meta,
    )
    db.add(prediction)
    db.commit()
    return prediction


def get_review_rows(db: Session, start_time=None, end_time=None):
    """(recording, prediction or None, review or None), newest first."""
    query = (
        db.query(models.Recording, models.RecordingPrediction, models.RecordingReview)
        .outerjoin(models.RecordingPrediction, models.RecordingPrediction.recording_id == models.Recording.id)
        .outerjoin(models.RecordingReview, models.RecordingReview.recording_id == models.Recording.id)
    )
    if start_time is not None:
        query = query.filter(models.Recording.recording_timestamp >= start_time)
    if end_time is not None:
        query = query.filter(models.Recording.recording_timestamp <= end_time)
    return query.order_by(models.Recording.recording_timestamp.desc(), models.Recording.id.desc()).all()


def get_review_row(db: Session, recording_id: int):
    return (
        db.query(models.Recording, models.RecordingPrediction, models.RecordingReview)
        .outerjoin(models.RecordingPrediction, models.RecordingPrediction.recording_id == models.Recording.id)
        .outerjoin(models.RecordingReview, models.RecordingReview.recording_id == models.Recording.id)
        .filter(models.Recording.id == recording_id)
        .first()
    )


def save_review(db: Session, recording_id: int, label: str, notes, reviewer):
    review = db.query(models.RecordingReview).filter(models.RecordingReview.recording_id == recording_id).first()
    if review is None:
        review = models.RecordingReview(recording_id=recording_id)
        db.add(review)
    review.label = label
    review.notes = notes
    review.reviewer = reviewer
    review.reviewed_at = datetime.datetime.utcnow()
    db.commit()
    return review


def delete_review(db: Session, recording_id: int) -> bool:
    deleted = db.query(models.RecordingReview).filter(models.RecordingReview.recording_id == recording_id).delete()
    db.commit()
    return deleted > 0
