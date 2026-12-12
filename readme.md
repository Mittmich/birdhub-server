# Birdhub server

Lightweight FastAPI server that ingests bird detections and recordings from [pigeonator](https://github.com/Mittmich/pigeonator) to be visualized by a metabase instance.
## Signing in

Every page, API call and recording needs a session cookie from the sign-in page
(`/login.html`) or HTTP Basic credentials, which is how pigeonator uploads.
nginx asks the API (`GET /auth/check`, see `app/auth.py`) before serving each
request.

- Users and passwords are the htpasswd file `nginx/.htpasswd` on the instance.
  Add a user or change a password with `htpasswd nginx/.htpasswd <user>`, then
  `docker compose restart fastapi`. Changing a password signs that user out
  everywhere.
- "Keep me signed in" (on by default) gives a 30-day cookie that is renewed
  while you use the site. Without it the cookie ends with the browser session
  (at most 12 hours).
- After 5 wrong passwords for a user from one address, sign-in waits a minute.
- Session cookies are signed with a key the API makes on first start and keeps
  in `db/session_secret`. Deleting that file signs everyone out.

## Live view

The *Live* page (`/live.html`) shows the camera picture a couple of times a
second, with the birds pigeonator has confirmed boxed in. pigeonator sends
pictures only while someone has the page open:

1. pigeonator keeps one request waiting at `GET /api/live/wait?timeout=20`.
   The answer is `{"watching": true}` as soon as a viewer connects, otherwise
   `false` after the timeout, and pigeonator asks again.
2. The page opens a WebSocket to `/api/live/ws`. While at least one is open,
   someone is watching.
3. pigeonator uploads frames to `POST /api/live/frame` (multipart: `frame`, a
   JPEG up to 2 MB, and `meta`, JSON with the device, time, size and boxes).
   The server keeps only the newest frame, in memory, and pushes it to every
   open socket as a JSON message followed by the JPEG. Each upload's reply
   tells pigeonator whether anyone is still watching.
4. Closing the page, or leaving it in a background tab, closes the socket.
   pigeonator then goes back to waiting.

The live state is kept in the API process, so the API runs as one worker.

## Review and AI performance

When pigeonator runs in review mode (`PGN_REVIEW=1`), it uploads videos of
motion as well as of detections. Each upload has a `review_meta` summary of
what it decided, stored in `recording_predictions`. Uploads without one are
"before review mode" (legacy) recordings.

**Review** (`/review.html`) shows the waiting videos, oldest first. Label each
one with a key:

| Key | Label | Counts as |
|---|---|---|
| 1 | Pigeon/crow landed: sat or walked on the balcony | positive |
| 2 | Pigeon/crow passing: flew through, or only a moment | counted on its own |
| 3 | Other bird | negative |
| 4 | No bird | negative |
| 0 | Unsure | left out |

The system's decision stays hidden until you've labelled a video, so it doesn't
sway you. Labels are stored in `recording_reviews` and can be changed or
removed later.

**AI performance** (`/performance.html`) measures the *sound decision*: a
pigeon or crow track reaching `minimum_detections`.
- Recall (TPR), false positive rate, precision, and false alarms per day, each
  with a 95 % Wilson interval.
- The confusion matrix. Each cell opens its videos on the Review page.
- Why landed birds were missed:
  - never seen
  - seen as another bird
  - seen, but the track stayed too short
- What other `minimum_detections` values would have done. This uses each
  video's longest pigeon/crow track, including tracks below consensus.
- Breakdowns by week and by model.

Passing pigeons that triggered the sound are shown on their own, not as false
alarms. Legacy recordings only add a precision figure, since misses weren't
recorded then.

API, under `/api`:
- `GET /review/recordings` (filters: status, source, trigger, outcome, label, time)
- `GET`/`PUT`/`DELETE /review/recordings/{id}`
- `GET /review/summary`
- `GET /performance/`

The code is in `app/routes/review.py` and `app/data/performance.py`.

## Pi health

pigeonator reports on itself to `POST /api/diagnostics/` (with the same Basic
credentials as its other uploads). The page `/health.html` shows whether the Pi is
running correctly, its latest readings, charts over 6 h / 24 h / 7 days and the
recent events.

```json
{
  "device": "balcony-pi",
  "event": "heartbeat",
  "timestamp": "2026-12-10T11:35:00",
  "version": "cxx-1.0",
  "uptime_s": 5400,
  "cpu_percent": 55.0,
  "load_1m": 2.2,
  "cpu_temp_c": 75.9,
  "mem_used_percent": 40.0,
  "disk_used_percent": 41.0,
  "throttled": 917504,
  "capture_fps": 10.0,
  "inference_ms": 65.0,
  "dropped_frames": 0,
  "message": null,
  "details": {"model": "bh_v4_320"}
}
```

`event` is one of `hello` (program started), `heartbeat` (about once a minute),
`bottleneck` (a resource limits the pipeline), `error` and `goodbye` (clean
shutdown). Every field but `event` and `timestamp` is optional; `throttled` is
the bit mask from `vcgencmd get_throttled`.

The server decides the state from what it received (`GET /api/diagnostics/status/`):

| State | When |
|---|---|
| ok | reporting, no problems |
| warning | reporting, but CPU ≥ 80 °C, throttled now, memory or disk ≥ 90 %, or a bottleneck/error in the last 15 min |
| offline | no message for 5 min |
| stopped | the last message was `goodbye` |
| unknown | never reported |

Messages are kept for 90 days.

## Deployment

Every push to `main` runs the tests and then deploys to the Lightsail instance
(`.github/workflows/deploy.yml`). The workflow logs in over SSH and runs
`deploy/deploy.sh`, which checks out the pushed commit in `~/birdhub-server`,
backs up the SQLite database to `~/birdhub-server/backups/` (the last 14 are
kept), rebuilds and restarts the containers with `docker compose up -d --build`
and waits until the API answers. Pull requests only run the tests; a deployment
can also be started by hand from the Actions tab.

The instance keeps its own files next to the checkout, all ignored by git:
`.env`, `nginx/.htpasswd`, `nginx/self-signed.crt`, `nginx/self-signed.key`,
`db/` (with the database and the session key) and `uploads/`.

GitHub settings (Settings → Secrets and variables → Actions, and an environment
named `production`):

| Name | Kind | Value |
|---|---|---|
| `LIGHTSAIL_HOST` | variable | the instance's IP address |
| `LIGHTSAIL_SSH_KEY` | secret | private key of a deploy key in `~ubuntu/.ssh/authorized_keys` |
| `LIGHTSAIL_KNOWN_HOSTS` | secret | output of `ssh-keyscan -t ed25519 <ip>` |
