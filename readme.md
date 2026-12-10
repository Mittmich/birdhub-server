# Birdhub server

Lightweight FastAPI server that ingests bird detections and recordings from [pigeonator](https://github.com/Mittmich/pigeonator) to be visualized by a metabase instance.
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
