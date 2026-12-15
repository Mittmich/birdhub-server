from pydantic import BaseModel, Field
from datetime import datetime
from typing import Any, Literal, Optional


class EffectorActionPost(BaseModel):
    action: str
    action_metadata: Optional[str] = None
    detection_timestamp: datetime
    action_timestamp: datetime


class SingleDetectionPost(BaseModel):
    detected_class: str
    detection_timestamp: datetime
    confidence: float
    track_uuid: Optional[str] = Field(None, max_length=64)


class DetectionPost(BaseModel):
    detections: list[SingleDetectionPost]


class RecordingPost(BaseModel):
    recording_timestamp: datetime
    recording_end_timestamp: datetime


class DetectionGet(SingleDetectionPost):
    id: int

    class Config:
        orm_mode = True


class DiagnosticsPost(BaseModel):
    """What a pigeonator device reports about itself.

    hello: the program started. heartbeat: periodic status (about once a
    minute). bottleneck: a resource limits the pipeline (e.g. detection slower
    than the camera, CPU throttled). error: something failed. goodbye: the
    program is shutting down cleanly.
    """

    device: str = Field("pigeonator", max_length=64)
    event: Literal["hello", "heartbeat", "bottleneck", "error", "goodbye"]
    timestamp: datetime
    message: Optional[str] = Field(None, max_length=2000)
    version: Optional[str] = Field(None, max_length=100)
    uptime_s: Optional[float] = Field(None, ge=0)
    cpu_percent: Optional[float] = Field(None, ge=0, le=100)
    load_1m: Optional[float] = Field(None, ge=0)
    cpu_temp_c: Optional[float] = None
    mem_used_percent: Optional[float] = Field(None, ge=0, le=100)
    disk_used_percent: Optional[float] = Field(None, ge=0, le=100)
    # vcgencmd get_throttled bit mask
    throttled: Optional[int] = Field(None, ge=0)
    capture_fps: Optional[float] = Field(None, ge=0)
    inference_ms: Optional[float] = Field(None, ge=0)
    dropped_frames: Optional[int] = Field(None, ge=0)
    details: Optional[dict[str, Any]] = None
