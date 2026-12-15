from sqlalchemy import Boolean, Column, ForeignKey, Integer, String, DateTime, Float

from .database import Base


class Detection(Base):
    """Model forbird detections."""

    __tablename__ = "detections"

    id = Column(Integer, primary_key=True, index=True)
    detected_class = Column(String, index=True)
    detection_timestamp = Column(DateTime, index=True)
    confidence = Column(Float)
    # The pigeonator track the detection belongs to (one bird's visit);
    # empty for detections sent before tracks were reported.
    track_uuid = Column(String, index=True, nullable=True)
    # add many to one relationship with recorindg model
    recording_id = Column(Integer, ForeignKey("recordings.id"))


class EffectorAction(Base):
    """Model for effector actions."""

    __tablename__ = "effector_actions"

    id = Column(Integer, primary_key=True, index=True)
    action = Column(String, index=True)
    action_metadata = Column(String)
    detection_timestamp = Column(DateTime, index=True)
    action_timestamp = Column(DateTime, index=True)
    # add many to one relationship with recording model
    recording_id = Column(Integer, ForeignKey("recordings.id"))
    # add relationship with detection model
    detection_id = Column(Integer, ForeignKey("detections.id"))


class Recording(Base):
    """Model for recordings."""

    __tablename__ = "recordings"

    id = Column(Integer, primary_key=True, index=True)
    recording_timestamp = Column(DateTime, index=True)
    recording_end_timestamp = Column(DateTime, index=True)
    # add path to recording file
    recording_file_path = Column(String, index=True)


class SunsetSunrise(Base):
    """Model for sunset and sunrise times."""

    __tablename__ = "sunset_sunrise"

    id = Column(Integer, primary_key=True, index=True)
    month = Column(Integer, index=True)
    day = Column(Integer, index=True)
    sunrise = Column(DateTime)
    sunset = Column(DateTime)
    city = Column(String, index=True)

class PiDiagnostics(Base):
    """A diagnostics message from a pigeonator device (hello, heartbeat, ...)."""

    __tablename__ = "pi_diagnostics"

    id = Column(Integer, primary_key=True, index=True)
    device = Column(String, index=True)
    event = Column(String, index=True)
    # The device's own clock, as sent.
    timestamp = Column(DateTime)
    # The server's clock in UTC: decides whether a device is online.
    received_at = Column(DateTime, index=True)
    message = Column(String)
    version = Column(String)
    uptime_s = Column(Float)
    cpu_percent = Column(Float)
    load_1m = Column(Float)
    cpu_temp_c = Column(Float)
    mem_used_percent = Column(Float)
    disk_used_percent = Column(Float)
    throttled = Column(Integer)
    capture_fps = Column(Float)
    inference_ms = Column(Float)
    dropped_frames = Column(Integer)
    # Anything else the device sends, as a JSON string.
    details = Column(String)


class RecordingPrediction(Base):
    """What pigeonator decided about a recording (review mode's review_meta)."""

    __tablename__ = "recording_predictions"

    id = Column(Integer, primary_key=True, index=True)
    recording_id = Column(Integer, ForeignKey("recordings.id"), unique=True, index=True)
    # motion or detection: what started the recording
    trigger = Column(String, index=True)
    # A target-class track reached minimum_detections: the sound decision.
    predicted_positive = Column(Boolean, index=True)
    predicted_class = Column(String)
    # Longest target-class track, also below consensus.
    longest_target_track = Column(Integer)
    minimum_detections = Column(Integer)
    effector_actions = Column(Integer)
    truncated = Column(Boolean)
    model = Column(String, index=True)
    version = Column(String)
    device = Column(String)
    # The whole summary as sent, for fields not in columns.
    raw = Column(String)


class RecordingReview(Base):
    """A person's label for a whole recording."""

    __tablename__ = "recording_reviews"

    id = Column(Integer, primary_key=True, index=True)
    recording_id = Column(Integer, ForeignKey("recordings.id"), unique=True, index=True)
    # landed, passing, other_bird, no_bird or unsure (see app/data/performance.py)
    label = Column(String, index=True)
    notes = Column(String)
    reviewer = Column(String)
    reviewed_at = Column(DateTime)
