"""Live view: the camera picture, sent by pigeonator while someone watches.

    pigeonator                         server                        browser
    GET  /live/wait?timeout=20  ─────▶ held until a viewer comes
                                       ◀──────────── WebSocket /live/ws (viewer)
    ◀── {"watching": true}
    POST /live/frame (JPEG + meta) ──▶ kept in memory ─────────────▶ meta, then JPEG
    ◀── {"watching": true|false}

Nothing is stored: the server keeps only the newest frame. pigeonator sends
frames only while at least one WebSocket is open, and learns from each
reply whether to go on. The state lives in this process, so the API must run
as a single worker (it does: one uvicorn process).
"""

import asyncio
import json
import time
from typing import Optional, Set

from fastapi import APIRouter, File, Form, HTTPException, UploadFile, WebSocket, WebSocketDisconnect

router = APIRouter(prefix="/live", tags=["live"])

MAX_WAIT_SECONDS = 30
MAX_FRAME_BYTES = 2 * 1024 * 1024
# A frame older than this is not shown to a new viewer.
FRESH_SECONDS = 10
# Sent to an idle viewer so proxies keep the connection open.
KEEPALIVE_SECONDS = 20


class LiveHub:
    def __init__(self) -> None:
        self.viewers = 0
        self.seq = 0
        self.meta: Optional[dict] = None
        self.jpeg: Optional[bytes] = None
        self.received: float = 0.0
        self._viewer_waiters: Set[asyncio.Future] = set()
        self._frame_waiters: Set[asyncio.Future] = set()

    @property
    def watching(self) -> bool:
        return self.viewers > 0

    @staticmethod
    def _wake(waiters: Set[asyncio.Future]) -> None:
        for waiter in waiters:
            if not waiter.done():
                waiter.set_result(None)
        waiters.clear()

    @staticmethod
    async def _wait(waiters: Set[asyncio.Future], timeout: float) -> None:
        waiter = asyncio.get_running_loop().create_future()
        waiters.add(waiter)
        try:
            await asyncio.wait_for(waiter, timeout)
        except asyncio.TimeoutError:
            pass
        finally:
            waiters.discard(waiter)

    async def wait_for_viewer(self, timeout: float) -> None:
        if not self.watching and timeout > 0:
            await self._wait(self._viewer_waiters, timeout)

    async def wait_for_frame(self, after: int, timeout: float) -> None:
        if self.seq <= after:
            await self._wait(self._frame_waiters, timeout)

    def viewer_joined(self) -> None:
        self.viewers += 1
        self._wake(self._viewer_waiters)

    def viewer_left(self) -> None:
        self.viewers = max(0, self.viewers - 1)

    def put_frame(self, meta: dict, jpeg: bytes) -> None:
        self.seq += 1
        self.meta = meta
        self.jpeg = jpeg
        self.received = time.monotonic()
        self._wake(self._frame_waiters)

    def fresh_frame(self) -> bool:
        return self.jpeg is not None and time.monotonic() - self.received < FRESH_SECONDS


hub = LiveHub()


@router.get("/wait")
async def wait_for_viewer(timeout: float = 20):
    """For pigeonator: answers once someone watches, or after `timeout` seconds."""
    await hub.wait_for_viewer(min(max(timeout, 0), MAX_WAIT_SECONDS))
    return {"watching": hub.watching}


@router.post("/frame")
async def post_frame(meta: str = Form(...), frame: UploadFile = File(...)):
    """For pigeonator: the newest camera frame (JPEG) and what is on it."""
    try:
        meta_data = json.loads(meta)
    except ValueError:
        raise HTTPException(status_code=400, detail="meta is not JSON")
    if not isinstance(meta_data, dict):
        raise HTTPException(status_code=400, detail="meta must be a JSON object")
    jpeg = await frame.read(MAX_FRAME_BYTES + 1)
    if len(jpeg) > MAX_FRAME_BYTES:
        raise HTTPException(status_code=413, detail="frame is larger than 2 MB")
    if not jpeg.startswith(b"\xff\xd8"):
        raise HTTPException(status_code=400, detail="frame is not a JPEG")
    hub.put_frame(meta_data, jpeg)
    return {"watching": hub.watching}


async def _send_frame(websocket: WebSocket) -> int:
    seq = hub.seq
    await websocket.send_text(json.dumps({
        "type": "frame",
        "seq": seq,
        "age_s": round(time.monotonic() - hub.received, 3),
        "meta": hub.meta,
    }))
    await websocket.send_bytes(hub.jpeg)
    return seq


@router.websocket("/ws")
async def live_socket(websocket: WebSocket):
    """For the Live page: each new frame as a JSON message and then the JPEG.

    While the socket is open, pigeonator is told someone is watching. A slow
    viewer gets the newest frame and skips the ones it missed.
    """
    await websocket.accept()
    hub.viewer_joined()
    # Notices the viewer leaving while no frames come.
    closed = asyncio.ensure_future(websocket.receive())
    try:
        # Show the newest frame at once if it is recent; an old one would
        # look live but is not, so wait for the next.
        sent = hub.seq
        if hub.fresh_frame():
            sent = await _send_frame(websocket)
        while True:
            next_frame = asyncio.ensure_future(hub.wait_for_frame(sent, KEEPALIVE_SECONDS))
            done, _ = await asyncio.wait({closed, next_frame}, return_when=asyncio.FIRST_COMPLETED)
            if closed in done:
                if closed.result().get("type") == "websocket.disconnect":
                    next_frame.cancel()
                    break
                closed = asyncio.ensure_future(websocket.receive())  # ignore what viewers send
                if next_frame not in done:
                    next_frame.cancel()
                    continue
            if hub.seq > sent and hub.jpeg is not None:
                sent = await _send_frame(websocket)
            else:
                await websocket.send_text(json.dumps({"type": "keepalive"}))
    except (WebSocketDisconnect, RuntimeError):
        pass
    finally:
        closed.cancel()
        hub.viewer_left()
