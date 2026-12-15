from fastapi import APIRouter, Depends
from datetime import datetime, timedelta
from typing import Literal, Optional
from ..data.crud import add_detections, get_detections_time_range, get_all_detections, aggregate_per_interval, count_times
from ..data.schemas import DetectionPost, DetectionGet
from ..data.database import get_db


router = APIRouter()


@router.get("/detections/", tags=["detections"])
async def read_detections(
    start: Optional[datetime] = None, end: Optional[datetime] = None, db=Depends(get_db)
) -> list[DetectionGet]:
    """Returns paginated detections, based on the time filters provided."""
    if start is None and end is None:
        return get_all_detections(db)
    return get_detections_time_range(db, start, end)


@router.post("/detections/", tags=["detections"])
async def post_detections(detections: DetectionPost, db=Depends(get_db)):
    """Add detections to the database."""
    add_detections(db, detections.detections)
    return {"message": "Detections added successfully!"}


@router.get("/detections/stats/", tags=["detections"])
async def get_detection_stats(db=Depends(get_db)):
    """Detections, tracks (bird visits) and occasions (recordings in which the
    sound played) today and in the last 7 and 30 days. The top-level
    today/7_days/30_days are the detections, as before."""
    now = datetime.now()
    starts = {
        "today": now.replace(hour=0, minute=0, second=0, microsecond=0),
        "7_days": now - timedelta(days=7),
        "30_days": now - timedelta(days=30),
    }
    result = {}
    for count in ("detections", "tracks", "occasions"):
        times = count_times(db, count, starts["30_days"], now)
        result[count] = {name: sum(1 for t in times if t >= start) for name, start in starts.items()}
    return {**result["detections"], "tracks": result["tracks"], "occasions": result["occasions"]}


@router.get("/detections/aggregates/", tags=["detections"])
async def get_detections_per_interval(
    start: datetime,
    end: datetime,
    interval: str,
    count: Literal["detections", "tracks", "occasions"] = "detections",
    db=Depends(get_db),
):
    """The number of detections, tracks or occasions per interval in a time range."""
    results = aggregate_per_interval(db, count, start, end, interval)
    return [{"timestamp": result[0], "count": result[1]} for result in results]
