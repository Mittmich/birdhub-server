"""Labelling recordings, and how well pigeonator's decisions match the labels.

See app/data/performance.py for the labels and what they count as.
"""
import datetime
import json
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field

from .. import auth
from ..data import crud, performance
from ..data.database import get_db
from ..data.settings import Settings, get_settings

router = APIRouter()

OUTCOMES = ("tp", "fp", "fn", "tn", "passing_triggered", "passing_quiet", "unsure")


class ReviewPut(BaseModel):
    label: str = Field(..., description="landed, passing, other_bird, no_bird or unsure")
    notes: Optional[str] = Field(None, max_length=2000)


def _summary(prediction) -> dict:
    if prediction is None or not prediction.raw:
        return {}
    try:
        summary = json.loads(prediction.raw)
        return summary if isinstance(summary, dict) else {}
    except ValueError:
        return {}


def _item(recording, prediction, review) -> dict:
    summary = _summary(prediction)
    predicted = prediction.predicted_positive if prediction is not None else None
    label = review.label if review is not None else None
    return {
        "id": recording.id,
        "recording_timestamp": recording.recording_timestamp,
        "recording_end_timestamp": recording.recording_end_timestamp,
        # Files are stored as /app/uploads/<name>; nginx serves them at /uploads/.
        "video": "/uploads/" + (recording.recording_file_path or "").split("/")[-1],
        # review: recorded in review mode, with a prediction. legacy: from
        # before, recorded because of a detection.
        "source": "review" if prediction is not None else "legacy",
        "prediction": None if prediction is None else {
            "trigger": prediction.trigger,
            "predicted_positive": predicted,
            "predicted_class": prediction.predicted_class,
            "longest_target_track": prediction.longest_target_track,
            "minimum_detections": prediction.minimum_detections,
            "effector_actions": prediction.effector_actions,
            "truncated": prediction.truncated,
            "model": prediction.model,
            "version": prediction.version,
            "device": prediction.device,
            "tracks": summary.get("tracks", []),
            "longest_tracks": summary.get("longest_tracks", {}),
        },
        "review": None if review is None else {
            "label": label,
            "notes": review.notes,
            "reviewer": review.reviewer,
            "reviewed_at": review.reviewed_at,
        },
        "outcome": performance.outcome(label, predicted) if prediction is not None else None,
    }


@router.get("/review/recordings", tags=["review"])
def list_recordings(
    db=Depends(get_db),
    status: str = Query("unreviewed", pattern="^(unreviewed|reviewed|all)$"),
    source: str = Query("review", pattern="^(review|legacy|all)$"),
    trigger: Optional[str] = Query(None, pattern="^(motion|detection)$"),
    outcome: Optional[str] = Query(None),
    label: Optional[str] = Query(None),
    start_time: Optional[datetime.datetime] = None,
    end_time: Optional[datetime.datetime] = None,
    order: str = Query("oldest", pattern="^(oldest|newest)$"),
    limit: int = Query(200, ge=1, le=1000),
    offset: int = Query(0, ge=0),
):
    """Recordings to review, or reviewed ones, e.g. one cell of the confusion matrix."""
    if outcome is not None and outcome not in OUTCOMES:
        raise HTTPException(status_code=422, detail=f"outcome must be one of {', '.join(OUTCOMES)}")
    if label is not None and label not in performance.LABELS:
        raise HTTPException(status_code=422, detail=f"label must be one of {', '.join(performance.LABELS)}")
    items = [_item(*row) for row in crud.get_review_rows(db, start_time, end_time)]
    if source != "all":
        items = [item for item in items if item["source"] == source]
    if status == "unreviewed":
        items = [item for item in items if item["review"] is None]
    elif status == "reviewed":
        items = [item for item in items if item["review"] is not None]
    if trigger is not None:
        items = [item for item in items if item["prediction"] and item["prediction"]["trigger"] == trigger]
    if outcome is not None:
        items = [item for item in items if item["outcome"] == outcome]
    if label is not None:
        items = [item for item in items if item["review"] and item["review"]["label"] == label]
    if order == "oldest":
        items.reverse()
    return {"total": len(items), "items": items[offset:offset + limit]}


@router.get("/review/summary", tags=["review"])
def review_summary(db=Depends(get_db)):
    """How many recordings are waiting, per source."""
    counts = {"review": {"unreviewed": 0, "reviewed": 0}, "legacy": {"unreviewed": 0, "reviewed": 0}}
    for recording, prediction, review in crud.get_review_rows(db):
        source = "review" if prediction is not None else "legacy"
        counts[source]["reviewed" if review is not None else "unreviewed"] += 1
    return counts


@router.get("/review/recordings/{recording_id}", tags=["review"])
def get_recording(recording_id: int, db=Depends(get_db)):
    row = crud.get_review_row(db, recording_id)
    if row is None:
        raise HTTPException(status_code=404, detail="No such recording.")
    return _item(*row)


@router.put("/review/recordings/{recording_id}", tags=["review"])
def put_review(
    recording_id: int,
    body: ReviewPut,
    request: Request,
    db=Depends(get_db),
    settings: Settings = Depends(get_settings),
):
    if body.label not in performance.LABELS:
        raise HTTPException(status_code=422, detail=f"label must be one of {', '.join(performance.LABELS)}")
    if crud.get_review_row(db, recording_id) is None:
        raise HTTPException(status_code=404, detail="No such recording.")
    crud.save_review(db, recording_id, body.label, body.notes or None, auth.request_user(request, settings))
    return _item(*crud.get_review_row(db, recording_id))


@router.delete("/review/recordings/{recording_id}", tags=["review"])
def delete_review(recording_id: int, db=Depends(get_db)):
    if not crud.delete_review(db, recording_id):
        raise HTTPException(status_code=404, detail="Not reviewed.")
    return {"deleted": True}


@router.get("/performance/", tags=["review"])
def get_performance(
    db=Depends(get_db),
    start_time: Optional[datetime.datetime] = None,
    end_time: Optional[datetime.datetime] = None,
    model: Optional[str] = None,
):
    rows, legacy_rows, unreviewed, models = [], [], 0, set()
    for recording, prediction, review in crud.get_review_rows(db, start_time, end_time):
        if prediction is None or prediction.predicted_positive is None:
            if prediction is None and review is not None:
                legacy_rows.append({"label": review.label})
            continue
        models.add(prediction.model or "unknown")
        if model is not None and (prediction.model or "unknown") != model:
            continue
        if review is None:
            unreviewed += 1
            continue
        rows.append({
            "recording_timestamp": recording.recording_timestamp,
            "label": review.label,
            "predicted_positive": prediction.predicted_positive,
            "longest_target_track": prediction.longest_target_track,
            "minimum_detections": prediction.minimum_detections,
            "model": prediction.model,
            "longest_tracks": _summary(prediction).get("longest_tracks", {}),
        })
    result = performance.compute(rows, legacy_rows)
    result["unreviewed"] = unreviewed
    result["models"] = sorted(models)
    return result
