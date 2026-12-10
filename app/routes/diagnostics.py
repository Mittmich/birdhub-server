"""Health reports from the pigeonator devices (Raspberry Pi)."""

import datetime
from typing import Optional

from fastapi import APIRouter, Depends, Query

from ..data import crud, models
from ..data.database import get_db
from ..data.schemas import DiagnosticsPost

router = APIRouter()

# pigeonator sends a heartbeat about once a minute.
OFFLINE_AFTER = datetime.timedelta(minutes=5)
# How long a bottleneck or error message keeps the status at "warning".
RECENT_PROBLEMS = datetime.timedelta(minutes=15)
CPU_TEMP_WARNING_C = 80.0
MEMORY_WARNING_PERCENT = 90.0
DISK_WARNING_PERCENT = 90.0
HISTORY_MAX_POINTS = 1500

# vcgencmd get_throttled: the low bits are the current state; the same
# conditions shifted by 16 bits mean "has happened since boot".
THROTTLED_NOW = {
    0x1: "under-voltage",
    0x2: "ARM frequency capped",
    0x4: "throttled",
    0x8: "soft temperature limit",
}


def iso_utc(value: Optional[datetime.datetime]) -> Optional[str]:
    return value.isoformat() + "Z" if value is not None else None


def metrics_of(row: Optional[models.PiDiagnostics]) -> dict:
    if row is None:
        return {}
    return {name: getattr(row, name) for name in crud.DIAGNOSTICS_METRICS}


def evaluate_health(
    latest: Optional[models.PiDiagnostics],
    latest_metrics: Optional[models.PiDiagnostics],
    recent_problems: list,
    now: datetime.datetime,
) -> tuple[str, list[dict]]:
    """Return the device state and the problems behind it.

    States: unknown (never reported), stopped (said goodbye), offline (silent
    for longer than OFFLINE_AFTER), warning (running, with problems), ok.
    """
    if latest is None:
        return "unknown", []
    if latest.event == "goodbye":
        return "stopped", []
    silent_for = now - latest.received_at
    if silent_for > OFFLINE_AFTER:
        minutes = int(silent_for.total_seconds() // 60)
        return "offline", [{"level": "critical", "text": f"No message for {minutes} min"}]

    problems = []
    m = latest_metrics
    if m is not None:
        if m.cpu_temp_c is not None and m.cpu_temp_c >= CPU_TEMP_WARNING_C:
            problems.append({"level": "warning", "text": f"CPU at {m.cpu_temp_c:.0f} °C"})
        if m.throttled:
            active = [text for bit, text in THROTTLED_NOW.items() if m.throttled & bit]
            if active:
                problems.append({"level": "warning", "text": "Now: " + ", ".join(active)})
        if m.mem_used_percent is not None and m.mem_used_percent >= MEMORY_WARNING_PERCENT:
            problems.append({"level": "warning", "text": f"Memory {m.mem_used_percent:.0f}% used"})
        if m.disk_used_percent is not None and m.disk_used_percent >= DISK_WARNING_PERCENT:
            problems.append({"level": "warning", "text": f"Disk {m.disk_used_percent:.0f}% full"})
    for row in recent_problems:
        label = "Error" if row.event == "error" else "Bottleneck"
        problems.append({"level": "warning", "text": f"{label}: {row.message or 'no details'}"})
    return ("warning" if problems else "ok"), problems


def resolve_device(db, device: Optional[str]) -> Optional[str]:
    """The requested device, or the most recently seen one."""
    if device:
        return device
    devices = crud.get_diagnostics_devices(db)
    return devices[0][0] if devices else None


@router.post("/diagnostics/", tags=["diagnostics"])
async def post_diagnostics(diagnostics: DiagnosticsPost, db=Depends(get_db)):
    """Store a diagnostics message from a device."""
    crud.add_diagnostics(db, diagnostics)
    return {"message": "Diagnostics added successfully!"}


@router.get("/diagnostics/devices/", tags=["diagnostics"])
async def get_devices(db=Depends(get_db)):
    return [
        {"device": device, "last_seen": iso_utc(last_seen)}
        for device, last_seen in crud.get_diagnostics_devices(db)
    ]


@router.get("/diagnostics/status/", tags=["diagnostics"])
async def get_status(device: Optional[str] = None, db=Depends(get_db)):
    """Whether the device is running correctly, with its latest readings."""
    now = crud.utc_now()
    device = resolve_device(db, device)
    if device is None:
        return {"device": None, "state": "unknown", "problems": []}
    latest = crud.get_latest_diagnostics(db, device)
    latest_metrics = crud.get_latest_diagnostics(db, device, events=["hello", "heartbeat", "bottleneck"])
    recent_problems = crud.get_diagnostics_since(
        db, device, now - RECENT_PROBLEMS, events=["bottleneck", "error"]
    )
    started = crud.get_latest_diagnostics(db, device, events=["hello"])
    state, problems = evaluate_health(latest, latest_metrics, recent_problems, now)
    return {
        "device": device,
        "state": state,
        "problems": problems,
        "server_time": iso_utc(now),
        "last_seen": iso_utc(latest.received_at) if latest else None,
        "last_event": latest.event if latest else None,
        "started_at": iso_utc(started.received_at) if started else None,
        "version": (started or latest).version if latest else None,
        "metrics_at": iso_utc(latest_metrics.received_at) if latest_metrics else None,
        "metrics": metrics_of(latest_metrics),
    }


@router.get("/diagnostics/history/", tags=["diagnostics"])
async def get_history(
    device: Optional[str] = None,
    hours: float = Query(24, gt=0, le=24 * 90),
    db=Depends(get_db),
):
    """Readings over the last `hours`, thinned to at most HISTORY_MAX_POINTS."""
    device = resolve_device(db, device)
    if device is None:
        return []
    rows = crud.get_diagnostics_since(
        db,
        device,
        crud.utc_now() - datetime.timedelta(hours=hours),
        events=["hello", "heartbeat", "bottleneck"],
    )
    step = max(1, -(-len(rows) // HISTORY_MAX_POINTS))
    return [
        {"received_at": iso_utc(row.received_at), "event": row.event, **metrics_of(row)}
        for row in rows[::step]
    ]


@router.get("/diagnostics/events/", tags=["diagnostics"])
async def get_events(
    device: Optional[str] = None,
    limit: int = Query(50, gt=0, le=500),
    db=Depends(get_db),
):
    """Starts, stops, bottlenecks and errors, newest first."""
    device = resolve_device(db, device)
    if device is None:
        return []
    return [
        {
            "received_at": iso_utc(row.received_at),
            "timestamp": row.timestamp.isoformat() if row.timestamp else None,
            "event": row.event,
            "message": row.message,
            "version": row.version,
        }
        for row in crud.get_diagnostics_events(db, device, limit)
    ]
