# Birdhub server

Lightweight FastAPI server that ingests bird detections and recordings from [pigeonator](https://github.com/Mittmich/pigeonator) to be visualized by a metabase instance.
## Pi health

pigeonator reports on itself to `POST /api/diagnostics/` (behind the same basic
auth as the other routes). The page `/health.html` shows whether the Pi is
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
`db/` and `uploads/`.

GitHub settings (Settings → Secrets and variables → Actions, and an environment
named `production`):

| Name | Kind | Value |
|---|---|---|
| `LIGHTSAIL_HOST` | variable | the instance's IP address |
| `LIGHTSAIL_SSH_KEY` | secret | private key of a deploy key in `~ubuntu/.ssh/authorized_keys` |
| `LIGHTSAIL_KNOWN_HOSTS` | secret | output of `ssh-keyscan -t ed25519 <ip>` |
