# Deployment and Hosting

Copy-paste steps for each hosting option. These steps assume Phases 0–7 of [BUILD_PLAN.md](BUILD_PLAN.md) are done, so the `Makefile`, `deploy/` and `.github/workflows/` files exist.

> **Golden rule (public repo):** secrets go in `.env` (gitignored) or the host's secret settings, never in a committed file. Before every push, run `git status` and check that `.env` isn't listed. CI runs gitleaks as a backstop.

## Options at a glance

| Option | Cost | Always on? | Who runs the daily refresh | Effort | Best for |
|--------|------|-----------|----------------------------|--------|----------|
| **A. Homelab (Docker Compose)** | $0 (your hardware) | Yes | Refresher container (cron) | Low | Primary, if you have a box that's always on |
| **B. GitHub Actions + Streamlit Community Cloud** | $0 | App sleeps when idle and wakes on visit (~30 s) | GitHub Actions cron | Lowest | Free public demo, zero servers |
| **C. GitHub Actions + Hugging Face Spaces (Docker)** | $0 | Sleeps after a period of inactivity | GitHub Actions cron | Low | Free alternative to B; runs the same Docker image |
| **D. Oracle Cloud "Always Free" VM** | $0 (card needed at signup) | Yes | Refresher container (cron) | Medium | Homelab-style hosting without your own hardware |
| **A+B hybrid** | $0 | Yes | GitHub Actions only | Low | Homelab serves the app; Actions does the refresh |

**Recommendation:** start with **B** (fastest to a working public URL, nothing to maintain). Move to or add **A** when you want it always on and private. Free-tier terms change, so check each provider's current limits when you sign up.

---

## Common setup (do once, on any machine)

```bash
git clone https://github.com/kevinofsydney/fight-analyser.git
cd fight-analyser
cp .env.example .env          # then edit .env; it is gitignored
make setup                    # installs uv deps
make check                    # lint + typecheck + tests should pass
```

First data load (local, about 30 seconds: downloads the ~150 MB fight-canon-db release, imports the UFC part, fetches upcoming cards and trains the models):

```bash
make backfill                 # full history from fight-canon-db + upcoming cards from ESPN
# or from the fallback source:
make backfill ARGS="--source greco"
make app                      # http://localhost:8501
```

---

## A. Homelab (Docker Compose)

**Needs:** any Linux box / NAS / Proxmox LXC/VM with Docker and the Compose plugin, about 1 GB RAM and 1 GB disk.

1. **Install Docker** (skip if already installed):
   ```bash
   curl -fsSL https://get.docker.com | sh
   sudo usermod -aG docker $USER && newgrp docker
   ```
2. **Clone and configure:**
   ```bash
   git clone https://github.com/kevinofsydney/fight-analyser.git
   cd fight-analyser
   cp .env.example .env
   nano .env            # set REFRESH_CRON, optional DISCORD_WEBHOOK_URL, APP_PASSWORD
   ```
3. **Build and start:**
   ```bash
   make docker-up       # = docker compose -f deploy/docker-compose.yml up -d --build
   ```
4. **First data load** happens automatically when the refresher starts (watch it with the `logs` command in step 6). To force one manually:
   ```bash
   docker compose -f deploy/docker-compose.yml exec refresher fightdb -v backfill
   ```
   *Alternative:* if the GitHub Actions data release (option B) already exists, set `DATA_RELEASE_URL` in `.env` and the app downloads the finished DB instead.
5. **Open:** `http://<homelab-ip>:8501`
6. **Check the daily refresh:**
   ```bash
   docker compose -f deploy/docker-compose.yml logs -f refresher
   ```
   The Status page in the app shows each run.
7. **Update to the latest code:**
   ```bash
   git pull && make docker-up
   ```
8. **Back up the data** (optional; the DB can always be rebuilt with a backfill):
   ```bash
   docker run --rm -v fightdb-data:/data -v "$PWD":/backup alpine \
     tar czf /backup/fightdb-$(date +%F).tgz -C /data .
   ```

### Shared Docker host (hardened variant)

On a box that also runs other services, use [`deploy/compose.homelab.yml`](../deploy/compose.homelab.yml) instead. It binds to one address (such as the host's Tailscale IP), stores data in a host directory, and adds memory/CPU limits, log rotation, `no-new-privileges` and a git-SHA image tag. Put these in the repo-root `.env` on the host:

```bash
BIND_ADDR=<tailscale-ip>     # never 0.0.0.0 on a shared host
HOST_PORT=8101
DATA_DIR=/srv/apps/fight-analyser   # owned by uid 1000 (the container user)
GIT_SHA=<short commit sha>
```

```bash
sudo docker compose -f deploy/compose.homelab.yml --env-file .env up -d --build
sudo docker compose -f deploy/compose.homelab.yml --env-file .env exec refresher fightdb errors --full
```

A refresh peaks at about 1.5 GB of RAM for about 10 seconds, and the app uses about 250 MB.

### Exposing the homelab instance outside your network (pick one)

| Method | Public? | Secret needed | Notes |
|--------|---------|---------------|-------|
| **Tailscale** | No, only your tailnet devices | None in repo | Simplest private access. Install Tailscale on the host and open `http://<tailscale-name>:8501`. |
| **Cloudflare Tunnel** | Yes, on your domain | `CLOUDFLARE_TUNNEL_TOKEN` in `.env` | No open ports. Add the `cloudflared` service via the compose profile `tunnel`. Put **Cloudflare Access** (free tier) in front to require a login. |
| Reverse proxy (Caddy / Traefik / NPM) | Yes | Depends | Use this if you already run one. Point it at `app:8501` and enable websockets (Streamlit needs them). |

### A+B hybrid (recommended if you use both)

Let GitHub Actions do the refresh (option B, steps B1–B3). On the homelab, set `DATA_RELEASE_URL` in `.env` and run only the `app` service:
```bash
docker compose -f deploy/docker-compose.yml up -d app
```
Your homelab never downloads upstream sources itself. It just pulls the finished DB from the release.

---

## B. Free: GitHub Actions (refresh) + Streamlit Community Cloud (app)

How it works: a daily GitHub Actions job downloads the upstream datasets and ESPN cards, builds `fightdb.duckdb`, and uploads it to a GitHub Release tagged `data-latest`. The Streamlit app downloads that file on startup and whenever its copy is older than `DB_MAX_AGE_HOURS`.

**B1. Allow Actions to publish releases**
GitHub repo → **Settings → Actions → General → Workflow permissions** → select **Read and write permissions** → Save.

**B2. (Optional) add secrets**
Repo → **Settings → Secrets and variables → Actions → New repository secret**:
- `DISCORD_WEBHOOK_URL` (only if you want card-change notifications)
- `ODDS_API_KEY` (only if you want daily upcoming Australian bookmaker odds)

**B3. Run the first refresh manually**
Repo → **Actions → "Daily refresh" → Run workflow**. The first run does a full backfill (a couple of minutes). When it finishes, **Releases** should show `data-latest` with `fightdb.duckdb` attached.
After this, it runs every day on the cron in `.github/workflows/refresh.yml`.

To enable upcoming bookmaker odds, add `ODDS_API_KEY` as a GitHub Actions repository secret (Settings → Secrets and variables → Actions). Get a key from [The Odds API](https://the-odds-api.com/). The refresh workflow reads the secret; it is not needed in Streamlit secrets. The app itself never calls The Odds API. The workflow makes at most one request per UTC calendar day, including manual runs: a release marker is reserved before the attempt so a failed refresh or retry does not spend another request that day. The local refresh also records daily attempts in its database. Separate installations do not share their local guards. Failed or empty requests are not retried until the next UTC day.

The Bout page links to the Daily refresh workflow: choose **Run workflow** there to request a refresh. If odds were already attempted that UTC day, the refresh updates other data but does not poll odds again. The manual run is not an instant refresh of the hosted app: it builds and publishes the database, and Streamlit may use its cached database for up to `DB_MAX_AGE_HOURS` (12 hours by default). The request uses Australian bookmakers and one head-to-head market, usually one API credit per non-empty response; [The Odds API documents the quota](https://the-odds-api.com/liveapi/guides/v4/).

**B4. Deploy the app**
1. Go to https://share.streamlit.io and sign in with GitHub.
2. **Create app** → pick the repo `kevinofsydney/fight-analyser`, branch `main`, main file `src/fightdb/app/Home.py`.
3. **Advanced settings → Python version:** 3.14.
4. **Advanced settings → Secrets** (TOML format; this is stored by Streamlit, not in git):
   ```toml
   DATA_RELEASE_URL = "https://github.com/kevinofsydney/fight-analyser/releases/download/data-latest/fightdb.duckdb"
   # APP_PASSWORD = "optional-owner-password"  # locks betting tools, picks, SQL and Status; analysis pages stay public
   # Expert picks on the Bout page (owner only; see NEXT_TASKS.md, M23):
   # EXPERT_PICKS_REPO = "owner/private-repo"
   # EXPERT_PICKS_TOKEN = "fine-grained token: that repo only, Contents read-only"
   ```
5. **Deploy.** You'll get a `*.streamlit.app` URL. (This project's app: https://fight-analyser.streamlit.app/.)

> Streamlit can't change an existing app's Python version. If the app was created with an older Python and shows a `SyntaxError` (the code needs 3.14), delete the app and deploy it again with 3.14, re-entering the secrets.

> Streamlit Community Cloud installs from the committed `requirements.txt` (generated by `make requirements`; CI fails if it drifts from `uv.lock`). The app pages add `src/` to the import path themselves, so no package install is needed.

**B5. Caveats**
- The app sleeps after a period with no visitors. The first visit wakes it (about 30 s).
- GitHub disables scheduled workflows in public repos after **60 days with no repo activity**. Build-plan task T9.3 adds a keepalive. You can also just push something occasionally.
- GitHub cron starts have been delayed by several hours. The app downloads the release when its cached DB exceeds `DB_MAX_AGE_HOURS` (12 hours by default), so newly published odds and results may not appear immediately.
- The data release is **public**, because the repo is public. See DECISIONS.md D15.

---

## C. Free alternative: Hugging Face Spaces (Docker)

Uses the same Docker image as the homelab. The refresh still runs in GitHub Actions (B1–B3).

1. https://huggingface.co → **New Space** → SDK **Docker** → hardware **CPU basic (free)** → visibility of your choice.
2. In the Space's **Settings → Variables and secrets**, add `DATA_RELEASE_URL` (and `APP_PASSWORD` if wanted).
3. Push the app to the Space. Either:
   - add the Space as a second git remote and push `main` (the Space reads `deploy/huggingface/README.md` metadata; T8.3 sets this up), or
   - add a GitHub Action that syncs to the Space on push to `main` (needs an `HF_TOKEN` **GitHub secret**, never committed).
4. The Space must listen on port **7860** (set `STREAMLIT_SERVER_PORT=7860` in the Space variables) or declare `app_port: 8501` in its README metadata.

Caveat: free Spaces go to sleep after a stretch of inactivity and wake on visit.

---

## D. Oracle Cloud Always Free VM (homelab in the cloud)

1. Sign up at https://www.oracle.com/cloud/free/ (needs a card for verification; Always Free resources aren't charged).
2. Create a VM: **Ampere A1 (ARM)** shape, Ubuntu 24.04, 1–2 OCPU and 6–12 GB RAM is plenty. Add your SSH public key.
3. In the VM's subnet security list, open nothing extra if you use Tailscale or Cloudflare Tunnel (recommended). Otherwise open TCP 8501.
4. SSH in and follow **option A** exactly. The Docker image must support `linux/arm64` (python:3.14-slim does; T7.3 should verify with `docker buildx`).

---

## Troubleshooting

| Symptom | Check |
|---------|-------|
| "Data is stale" banner | Status page → last run error. Homelab: `docker compose logs refresher`. Free path: Actions tab → latest "Daily refresh" run. |
| Refresh fails with validation errors | An upstream changed format. Check the `scrape_runs` error to see which source. Run `make fixtures`, then `make test`, and fix that adapter. History sources fail over automatically. ESPN failures only affect upcoming cards. |
| Upcoming fighter shows "no UFC history" but isn't a debutant | Identity match failed. Add a line to `data/overrides/fighter_identity.yaml` (ESPN ID → fighter ID) and commit it. |
| App can't find DB | Homelab: is the `fightdb-data` volume mounted at `/data`, with `DB_PATH=/data/fightdb.duckdb`? Free: is `DATA_RELEASE_URL` set, and does the release asset exist? |
| DuckDB "database is locked" | Only the refresher should open the DB read-write. The app must use `read_only=True`. Refresh writes to a temp file and renames it over the live one. |
| Accidentally committed a secret | **Rotate the secret immediately** (revoke the key/webhook). Then purge it from history (`git filter-repo`) and force-push. Assume anything pushed to a public repo has already been copied. |
