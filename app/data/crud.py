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
