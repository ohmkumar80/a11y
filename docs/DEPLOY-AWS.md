# Deploying to AWS (single EC2 box, demo)

Status: **demo deployment on one t3.small.** Not a production setup. No secrets belong in this file.

## What runs where

One Ubuntu 24.04 EC2 instance runs the whole stack with Docker Compose (`deploy/docker-compose.prod.yml`, installed on the server as `~/a11y/docker-compose.yml`):

| Container | Role | Memory ceiling |
|---|---|---|
| caddy | HTTPS reverse proxy, gets the Let's Encrypt certificate itself. The only thing listening on the internet (80, 443). | 64 MB |
| web | Next.js UI. Proxies `/api/*` to the API. | 384 MB |
| api | FastAPI | 384 MB |
| worker | Celery general worker (1 job at a time) | 400 MB |
| beat | Celery scheduler (exactly one) | 160 MB |
| web-worker | Chromium scanner (1 scan at a time) | 1100 MB |
| docs-worker | Report rendering and veraPDF (1 job at a time, Java heap 384 MB) | 800 MB |
| postgres | PostgreSQL 16 | 384 MB |
| redis | Celery broker | 96 MB |
| s3 | RustFS, S3-compatible file storage | 256 MB |
| mailpit | Catches all outgoing email, localhost only | 64 MB |
| migrate, s3-init | One-shot: run Alembic migrations, create the bucket | |

The ceilings add up to more than 2 GiB on purpose: they are caps, not reservations, and only one scan or one report runs at a time. A 2 GB swap file is the safety net. This is sized for **one user at a time**.

**Not run on this box: ClamAV** (needs 1-1.5 GB). Because of that the server runs with `ENV=development` (production refuses to turn the virus scan off), and after first login an administrator must set `documents.safety` -> `malware_scan` to `off` in `/admin` -> Settings. Until that is done, uploaded documents are held waiting for a scanner that does not exist. Uploaded files are **not virus-scanned** on this box.

Other deliberate differences from the dev stack: no demo seed (the dev seed creates accounts with public passwords), no published database/Redis/S3 ports, secrets come from the server's `.env`, cookies are `Secure`.

## The server

| Item | Value |
|---|---|
| Region | `ap-south-2` (Hyderabad), AWS CLI profile `EC2` |
| Instance | `a11y`, t3.small, Ubuntu 24.04 LTS (amd64) |
| Instance ID | `i-050bb960e5ab4cc7f` (AZ `ap-south-2b`) |
| Volume ID | `vol-09e97c29c43354936` (30 GB gp3, tags `Name=a11y`, `Backup=daily`, deleted with the instance) |
| Elastic IP | `18.60.230.237` (`eipalloc-09a2e0c3ac9637dbb`) |
| Security group | `a11y-web` (`sg-010f0ef3e7472f283`): 80 and 443 from anywhere, 22 only from the operator's IP /32 |
| SSH | `ssh -i ~/Downloads/9D-POC.pem ubuntu@<elastic-ip>` (key pair `9D-POC`) |
| Domain | `a11y.9th-direction.com`: DNS **A** record to the Elastic IP, no AAAA, "DNS only" if the DNS host is Cloudflare so Caddy can get the certificate |
| CPU credits | `standard` (throttled, never billed for surplus) |
| IMDS | IMDSv2 required, hop limit 1 (containers cannot reach the instance metadata service) |

If your home or office IP changes, port 22 stops working until the security group rule is updated.

The existing instances (`finance-9th-direction`, `orjur-court-api-hyderabad`) and their security groups, IPs and volumes are not part of this and are not modified.

## Layout on the server (`~/a11y`)

```text
docker-compose.yml  Caddyfile  .env (secrets, chmod 600)  .env.example
compose.sh          docker compose with the current image tag; use it instead of `docker compose`
release.sh          switch release / rollback / status
backup.sh           daily backup (cron)
.release/           current and previous image tags
data/               postgres, redis, s3 (customer files), caddy (certificates)   <- persistent data
backups/            pg-*.dump and s3-*.tar.gz, 7 days kept
```

## First-time setup

Run from your Mac, inside the repo, on the branch/commit that contains `deploy/`:

```sh
export A11Y_HOST=<elastic-ip>            # or the domain once DNS resolves
deploy/deploy.sh setup                   # uploads deploy files, installs Docker, 2 GB swap, folders, backup cron
```

Then fill in the server's `.env` (placeholders say `CHANGE_ME`; `release.sh` refuses to start until none are left):

```sh
ssh -i ~/Downloads/9D-POC.pem ubuntu@$A11Y_HOST
nano ~/a11y/.env          # generation commands are in the comments at the top of the file
```

Generate the values on your own machine and paste them in, or `scp` a prepared file to `~/a11y/.env` (then `chmod 600` it). Keep a copy of `A11Y_MASTER_KEYS` somewhere safe: admin-entered secrets (AI provider keys) cannot be decrypted without it. The database passwords are applied when Postgres first initialises; changing them in `.env` afterwards does not change them inside the database.

Create the DNS A record **before** the first release, so Caddy's certificate request succeeds the first time.

## Deploying and updating

Everything is built from a clean `git archive` of a commit, never the working tree, so uncommitted work is not shipped. Images are built on the Mac for `linux/amd64` (never on the server), tagged with the short commit hash, and shipped with `docker save | gzip | ssh … docker load`. No registry.

```sh
export A11Y_HOST=<elastic-ip>
git switch <branch> && git status       # commit what you want to ship; only the commit is deployed
deploy/deploy.sh deploy                 # build + ship + release the current HEAD
```

or step by step:

```sh
deploy/deploy.sh build [ref]            # 4 images, amd64, tag = short commit hash
deploy/deploy.sh ship <tag>             # skips images the server already has
deploy/deploy.sh release <tag>          # upload deploy files from that commit, switch the server to <tag>
deploy/deploy.sh status                 # tags, containers, free -m, disk
```

A release re-creates the containers on the new images, runs the migrations, and waits for the API to be healthy. The previous release's images stay on the server; older ones are pruned.

### Rollback

```sh
deploy/deploy.sh rollback
# or on the server: ~/a11y/release.sh --rollback
```

This switches back to the previous image tag within about a minute. **Database migrations are not undone.** If a release added a migration that the old code cannot live with, restore the pre-release database dump (below) instead.

### First login

1. On the server: `cd ~/a11y && ./compose.sh exec api python -m a11y_api.admin_cli you@example.com` (prompts for a password; it is never put on the command line).
2. Sign in at `https://a11y.9th-direction.com/login`, open `/admin` -> Settings -> `documents.safety` and set `malware_scan` to `off`.
3. Email never leaves the box. Read it through a tunnel: `ssh -i ~/Downloads/9D-POC.pem -L 8025:localhost:8025 ubuntu@<elastic-ip>`, then open http://localhost:8025.

## Operations

```sh
cd ~/a11y
./compose.sh ps                          # containers and health
./compose.sh logs --tail=100 api         # logs (rotated: 3 x 10 MB per container)
./compose.sh restart web                 # restart one service
free -m                                  # memory headroom
```

All containers use `restart: unless-stopped`, and Docker starts on boot, so the stack comes back after a reboot or `docker restart`.

## Backups

- `backup.sh` runs from `/etc/cron.d/a11y-backup` daily at 02:30 IST (21:00 UTC). It writes a consistent `pg_dump` and a tarball of `data/s3` into `~/a11y/backups` and deletes files older than 7 days. Log: `~/a11y/backups/backup.log`.
- These copies sit on the same disk, so they protect against mistakes, not against losing the instance. The volume is tagged `Backup=daily` so an EBS snapshot policy (Data Lifecycle Manager) can target it. **The snapshot policy has not been created**; it is a separate step.
- Restore the database: `./compose.sh exec -T postgres sh -c 'pg_restore -U postgres -d "$POSTGRES_DB" --clean --if-exists' < backups/pg-<stamp>.dump` (stop `api worker beat web-worker docs-worker` first).

## Verified state (2026-11-29, release `b7eed18ae7`)

- All 11 long-running containers up; `migrate` and `s3-init` exited 0 (bucket `a11y-demo` created).
- `https://a11y.9th-direction.com` returns 200 with a Let's Encrypt certificate (valid to 2027-02-27); http redirects to https; `/api/health/ready` reports Postgres and Redis ok.
- From the internet only 80, 443 (and 22 from the operator IP) answer; 5432, 6379, 9000, 8025, 3000 and 8000 are closed.
- `docker restart` of every container: stack healthy again in under 15 s, site and API respond.
- Manual `backup.sh` run produced a `pg_dump` and an `s3` tarball.
- Idle memory (`free -m`): 1905 MB total, 1158 MB used, **747 MB available**, swap 3 MB of 2047 MB used. Largest containers idle: docs-worker 131 MB, worker 112 MB, web-worker 103 MB.
- Disk: 12 GB of 29 GB used, of which the 10 images are 7.6 GB.
- Not yet exercised: a real website scan and a PDF report (needs a first admin login), a full instance reboot, restoring from a backup.

## Known limits of this setup

- One user at a time. A second concurrent scan or report waits in the queue.
- No virus scanning of uploads (no ClamAV); `ENV=development`.
- No real email delivery (Mailpit only).
- Single instance: no high availability, and the scanner shares a host with the database. The egress proxy and IMDSv2 hop limit are the controls keeping scans away from internal addresses.
- To move to production later: resize the instance (at least 4 GiB, ClamAV included), add ClamAV, set `ENV=production`, re-enable `malware_scan`, configure real SMTP, and consider real S3 and managed Postgres.
