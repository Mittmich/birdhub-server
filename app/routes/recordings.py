import uuid
from typing import Optional
import datetime
from fastapi import APIRouter, Depends, UploadFile, File, HTTPException, Form, Query
from ..data.crud import RECORDING_KINDS, add_prediction, add_recording, get_recordings_with_kind
from ..data.schemas import RecordingPost
from ..data.database import get_db
from ..data.settings import Settings, get_settings

router = APIRouter()


@router.get("/recordings/", tags=["recordings"])
async def get_recordings_route(
    db=Depends(get_db),
    start_time: Optional[datetime.datetime] = None,
    end_time: Optional[datetime.datetime]= None,
    # sound: the sound played; bird: a bird was confirmed, no sound; motion:
    # review mode's motion without a confirmed bird. Several: comma-separated.
    kind: Optional[str] = None,
    ):
    # initialize end_time to current time if not provided
    if end_time is None:
        # add end time as now plus one day for timezone differences
        end_time = datetime.datetime.now() + datetime.timedelta(days=1)
    if start_time is None:
        start_time = datetime.datetime(1970, 1, 1)
    recordings = get_recordings_with_kind(db, start_time, end_time)
    if kind:
        kinds = {k.strip() for k in kind.split(",") if k.strip()}
        unknown = kinds - set(RECORDING_KINDS)
        if unknown:
            raise HTTPException(status_code=422, detail=f"kind must be among {', '.join(RECORDING_KINDS)}")
        recordings = [r for r in recordings if r["kind"] in kinds]
    return recordings

@router.post("/recordings/", tags=["recordings"])
async def post_recording(
    db=Depends(get_db),
    file: UploadFile = File(...),
    settings: Settings = Depends(get_settings),
    recording_timestamp: datetime.datetime = Form(...),
    recording_end_timestamp: datetime.datetime = Form(...),
    # Review mode: pigeonator's JSON summary of what it decided.
    review_meta: Optional[str] = Form(None),
):
    # check whether file is an mp4 basd on file extension
    if not file.filename.endswith(".mp4"):
        raise HTTPException(status_code=400, detail="Only mp4 files are allowed!")
    # Save the file to the upload folder
    filename = f"{uuid.uuid4().hex}.mp4"
    file_path = f"{settings.upload_folder}/{filename}"
    with open(file_path, "wb") as f:
        f.write(file.file.read())
    # Add the recording to the database
    recording = add_recording(
        db,
        RecordingPost(
            recording_timestamp=recording_timestamp,
            recording_end_timestamp=recording_end_timestamp,
        ),
        file_path,
    )
    if review_meta:
        add_prediction(db, recording.id, review_meta)
    return {"message": "Recording added successfully!", "id": recording.id}
