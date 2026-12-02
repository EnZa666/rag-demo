# PER-12 runbook: roll current master out to Cloud Run (API auth, embedded widget, CORS, per-visitor rate limits)

* Tickets closed by this deploy (Linear): **PER-12** (roll the API auth change out to Cloud Run), **PER-20** AC-17 (the widget works on the deployed service, desktop and phone) and **PER-22** (rate limits count each visitor behind Cloud Run). See 8.3.
* Sources of truth: `docs/api-auth/spec.md` → "Risks and rollout" (Current GCP setup, Deployment steps 1–9, Rollback, Rotating a secret), acceptance criterion **AC-15**; `docs/floating-widget/spec.md` (AC-17); [`docs/embedding.md`](../embedding.md) ("The script tag", "[Hosting setups](../embedding.md#hosting-setups)", "[Content Security Policy](../embedding.md#content-security-policy)"); `ARCHITECTURE.md` §5.
* Code checked: `master` at **`b4502fa`** (merge of PR #23, PER-22). CI (`pytest`, including the Playwright widget tests) on that commit: **success** (push run finished 2026-11-27 11:56 Paris time).
* Written: 2026-11-26 for `7fd108d`; **updated 2026-11-27 for `b4502fa`**. This runbook was prepared without running any cloud command. Every value marked `<…>` is a placeholder.

> **History.** The first version of this runbook targeted `master` at `7fd108d` (API auth only, PER-8 to PER-11) and was tested locally against that commit (see "History" under 6.4). PER-12 is still open: that version was not deployed. `master` has since gained the embedded widget, the CORS / `/ws` `Origin` check and per-visitor rate limits. **Deploy `b4502fa` or later, not `7fd108d`.**

> **Routine deploys (PER-44).** To ship a new `master` without changing env vars, use `scripts/deploy.ps1`, described in [section 12](#12-routine-deploys-scriptsdeployps1-per-44). It builds from a clean clone or worktree at `origin/master`, stops at the first failure, deploys the digest of its own build and checks `/health` afterwards. Sections 1–11 are the one-off PER-12 rollout.

**How to read the markers**

* No marker: read from the ticket, `docs/api-auth/spec.md` or the code.
* **[inferred]**: my own reasoning or general Cloud Run / gcloud knowledge. It is not in the ticket or the repo. Check it before relying on it.
* **[differs from ticket]**: a ticket or spec says something else, or misses something the merged code needs. See section 11 for the list.

---

## 1. Overview

### What changes in production

The `rag-demo` Cloud Run service moves from the pre-auth build to `master` at `b4502fa`, which contains:

| Ticket | PR | Change in production |
|---|---|---|
| | | **API auth (the original scope of this runbook, `7fd108d`)** |
| PER-8 | #5 (eval.py follow-ups in #6, #7; tests/CI in #8, #9) | `POST /chat` needs `Authorization: Bearer <CHAT_API_KEY>` (or a session token). Otherwise `401` with `WWW-Authenticate: Bearer` and `{"detail":"Not authenticated"}`. `scripts/eval.py` gets `--api-key`. `/admin/upload` key check becomes constant-time. |
| PER-9 | #10 | `GET /health` stays open but returns `{"status":"ok","db":"error"}` with no error text when the DB fails. |
| PER-10 | #11 | New `POST /auth/session` (no credential, 10 requests/min per IP) issues a 30-minute HMAC token bound to one `session_id`. `/chat` accepts that token only when the body's `session_id` matches. |
| PER-11 | #12 | `WS /ws/{session_id}` needs subprotocols `["bearer", <token or API key>]`. With none, the handshake fails with `403`. Expired tokens close the socket with `4401`. The widget gets a token and reconnects by itself. |
| | | **Added since `7fd108d`** |
| PER-14, PER-16 to PER-19, PER-21 | #14, #16, #17, #18, #19, #22 | **Embedded widget.** `GET /` is now a sample host page ("Meridian Labs", `static/sample.html`) that loads the widget with one `<script type="module" src="/widget/rag-widget.js" data-rag-widget>` tag. A launcher button sits bottom-right; it opens a panel (`closed` / `compact` / `large`; below 640 px wide an open panel fills the screen; `Esc` steps down one level). The panel keeps the conversation and its state for the tab (`sessionStorage`), shows an unread dot for replies that arrive while closed, and reads `data-*` settings from the script tag. **A closed widget makes no API requests**; the chat socket is open only while the panel is open and the tab is visible (PER-21). New routes: `/widget/*` (the bundle, with vendored `marked` and `DOMPurify`, byte-identical to their official npm releases) and `/static/*` (the sample page's CSS). **Gone:** the old full-page chat (`static/index.html`) and `static/widget.js`. |
| PER-15 | #15 | **Allowed origins.** Optional env var `CORS_ALLOWED_ORIGINS` (empty = same-origin only; no CORS headers at all). `/ws` now checks the handshake's `Origin`: none (non-browser), the service's own origin, or a listed origin; anything else is refused with `403` before the credential is checked. The Dockerfile `CMD` gains `--proxy-headers`. **Not set in this deploy** (see the decision box in 4.5). |
| PER-20 | #21 | Docs only: `README.md` "Embedding the chat widget", "Hosting setups", "Content Security Policy" (now in [`docs/embedding.md`](../embedding.md), PER-24); `ARCHITECTURE.md` describes the embedded widget. Its AC-17 (the widget works on the deployed service, desktop and phone) is checked by this runbook (6.5). |
| PER-22 | #23 | **Per-visitor rate limits.** Optional env var `TRUSTED_PROXY_HOPS` (0–5, default 0). With N > 0 the per-IP limits on `POST /auth/session` (10/min) and `POST /chat` (20/min) key on the Nth `X-Forwarded-For` entry from the right; entries further left (client-controlled) are never used; a missing or non-IP entry falls back to the peer address. Behind Cloud Run the peer is Google's front end, so without it every visitor shares one bucket. Each process logs one line `Rate-limit key source: peer=… X-Forwarded-For=… TRUSTED_PROXY_HOPS=… -> key=…` at `WARNING`, so it reaches the logs without any logging configuration (on `b4502fa` it was logged at `INFO` and dropped; the logging fix merged after it is needed, see 6.8 A). **This deploy sets `TRUSTED_PROXY_HOPS=1`.** |

Env vars this deploy adds (all with `--update-env-vars`, see step 5):

| Name | Value | Why |
|---|---|---|
| `CHAT_API_KEY` | new secret | **Required**: `load_config()` raises `ValueError` at startup without it. |
| `SESSION_TOKEN_SECRET` | new secret, at least 32 bytes | **Required**, same as above. |
| `TRUSTED_PROXY_HOPS` | `1` | Optional to the code, but needed on Cloud Run for per-visitor limits (PER-22). Anything but a whole number 0–5 makes start-up fail. |
| `CORS_ALLOWED_ORIGINS` | **not set** | The sample page, the widget and the API are all served by this one service, so the widget is same-origin. See 4.5. |

So **the new image will not start without `CHAT_API_KEY` and `SESSION_TOKEN_SECRET`**, and the service ends with **10** env vars (7 existing + 3 new; see step 6).

Why: before this change anyone with the URL could spend the paid Ark LLM/embedding quota through `/chat` or `/ws`, write into any session's checkpoint thread, and read DB error text from `/health`. The widget work turns the demo into the embeddable widget clients will host, and PER-22 stops one visitor from using up the token limit for everyone.

### Expected downtime and risk

* **Downtime: none expected for the service.** Cloud Run keeps the old revision serving until the new one is Ready. If the new revision fails to start (for example a missing env var), traffic stays on the old revision. **[inferred: standard Cloud Run behaviour]**
* **Breaking change for clients, by design.** At the moment traffic moves:
  * `scripts/eval.py` and any other HTTP client without the new key get `401`.
  * Browser tabs that loaded the **old** full-page chat before the switch run the old `widget.js`, which opens `/ws` with no token. Their reconnects get `403`. Users must reload the page, which then shows the new sample page with the launcher. Open WebSocket connections on the old revision drop when its instances shut down. **[inferred]**
  * Anyone who bookmarked or linked `/static/index.html` or `/static/widget.js` gets `404`; `/` is the entry point now.
* **Risk: low to medium.** The code is tested (CI green, including the Playwright widget tests). The main operational risks are:
  1. Using `--set-env-vars` by mistake, which wipes the 7 existing settings (Supabase, Ark, Slack, admin key) and breaks the service. See the warning in step 5.
  2. Leaking a secret into shell history, logs or a ticket.
  3. Deploying a different build than intended (`:latest` drift). This runbook deploys by digest.
  4. A wrong `TRUSTED_PROXY_HOPS` (for example a typo such as `l` instead of `1`) stops the new revision from starting. That is safe (traffic stays on the old revision) but blocks the deploy; fix the value and redeploy.
  5. Setting `CORS_ALLOWED_ORIGINS` to a bad value (`*`, a path) also stops start-up. This deploy does not set it.
* Rollback is one command (section 7) and takes effect in seconds. It also brings back the old full-page chat (no launcher).

---

## 2. Prerequisites

### Tools on your machine

* `gcloud` CLI, logged in as a human with access: `gcloud auth login`.
* `git`, `curl`, and `python` (or `py` on Windows) or `openssl` (both ship with Git for Windows).
* For the WebSocket tests (6.4):
  * [`uv`](https://docs.astral.sh/uv/), which fetches the `websockets` package for the 6.4 script (`uv run --no-project --with websockets …`), or Python with `websockets` (`pip install websockets` in a throwaway venv). **[inferred]**
  * Optional: [`websocat`](https://github.com/vi/websocat), for the untested alternative in 6.4.
* For the widget check (6.5): a desktop browser with DevTools (Chrome or Edge: device toolbar for the 375 × 667 check). A real phone is a nice extra, not required.
* For the rate-limit check (6.8): a **second network** for one request, for example a phone on mobile data (Wi-Fi off) or Cloud Shell.
* A shell with bash syntax: Git Bash or Cloud Shell, as the spec says. All commands below are bash.
* A password manager to store the two new secrets.

### Values (from the ticket and spec)

| Item | Value |
|---|---|
| Project | `<PROJECT_ID>` |
| Region | `us-central1` |
| Cloud Run service | `rag-demo` |
| Service URL | `https://rag-demo-<SERVICE_HASH>-uc.a.run.app` (spec). The keep-alive job calls the other URL form, `https://rag-demo-<PROJECT_NUMBER>.us-central1.run.app`. Both point at the same service. |
| Image repository | `us-central1-docker.pkg.dev/<PROJECT_ID>/rag-demo/app` |
| Build config | `cloudbuild.yaml` (builds `deploy/Dockerfile`, pushes `:latest` only) |
| Runtime service account | `<PROJECT_NUMBER>-compute@developer.gserviceaccount.com` (default compute SA) |
| Existing env vars (7) | `ARK_API_KEY`, `SUPABASE_URL`, `SUPABASE_ANON_KEY`, `SUPABASE_DB_URL`, `SUPABASE_SERVICE_ROLE_KEY`, `SLACK_WEBHOOK_URL`, `ADMIN_API_KEY` (all plain env vars) |
| Secret Manager | **Not enabled**. Moving to it is out of scope for PER-12. |
| Keep-alive | Cloud Scheduler job `rag-demo-keepalive`, `*/10 * * * *`, `GET …/health`, no auth header |
| Max instances | `1` (PER-22 ticket: "The service runs with `--max-instances 1`"). The rate limits live in each instance's memory, so the 429 test in 6.8 assumes one instance. Checked in 3.5. |
| Env vars after this deploy (10) | the 7 above + `CHAT_API_KEY`, `SESSION_TOKEN_SECRET`, `TRUSTED_PROXY_HOPS`. `CORS_ALLOWED_ORIGINS` stays unset. |

### IAM roles you need **[inferred]**

The ticket only says "a human with project access". `roles/owner` or `roles/editor` on the project covers everything. With least privilege, you need:

| Role | For |
|---|---|
| `roles/run.developer` (or `roles/run.admin`) | `gcloud run deploy`, `services describe`, `update-traffic` |
| `roles/iam.serviceAccountUser` on `<PROJECT_NUMBER>-compute@developer.gserviceaccount.com` | Deploying a revision that runs as that service account |
| `roles/cloudbuild.builds.editor` | `gcloud builds submit` |
| Write access to the Cloud Build source bucket (`gs://<PROJECT_ID>_cloudbuild`), for example `roles/storage.admin` | Uploading the build source |
| `roles/artifactregistry.reader` | Reading the image digest |
| `roles/serviceusage.serviceUsageConsumer` | Using the APIs above |
| `roles/cloudscheduler.jobRunner` (or `roles/cloudscheduler.admin`) | `gcloud scheduler jobs run` / `describe` |
| `roles/logging.viewer` | `gcloud logging read` |

### Confirm you are pointed at the right project

The spec's step 1 runs `gcloud config set project`, which changes your **global** gcloud config. To avoid leaving it pointed at this project afterwards, this runbook sets `CLOUDSDK_CORE_PROJECT` for this shell only. The spec's command works too. **[inferred: preference, not required]**

```bash
# Step 1 (spec): shell variables
PROJECT="<PROJECT_ID>"     # replace with the real project ID
REGION=us-central1
SERVICE=rag-demo
IMAGE=us-central1-docker.pkg.dev/$PROJECT/rag-demo/app
export CLOUDSDK_CORE_PROJECT=$PROJECT     # this shell only; or: gcloud config set project $PROJECT

gcloud auth list --filter=status:ACTIVE --format="value(account)"   # your own account, not a service account
gcloud config list --format="value(core.project)"                    # must print <PROJECT_ID>
gcloud run services list --region $REGION --format="value(metadata.name)"   # must include rag-demo
```

Stop if the account or project is not what you expect.

---

## 3. Pre-flight checks

Do these **before** generating secrets or building. Nothing here changes anything.

### 3.1 Record the current revision, image digest and traffic (spec step 3)

```bash
PREV_REVISION=$(gcloud run services describe $SERVICE --region $REGION \
  --format="value(status.latestReadyRevisionName)")
PREV_DIGEST=$(gcloud run revisions describe $PREV_REVISION --region $REGION \
  --format="value(status.imageDigest)")
echo "PREV_REVISION=$PREV_REVISION"
echo "PREV_DIGEST=$PREV_DIGEST"

# Current traffic split. Expect 100% to the latest revision.
gcloud run services describe $SERVICE --region $REGION --format="yaml(status.traffic)"
```

Write `PREV_REVISION` and `PREV_DIGEST` in your deploy notes (they are not secret). You need them for rollback, even if this shell closes.

If traffic is **not** 100% on `PREV_REVISION` (for example a split or a pinned older revision), stop and find out why before continuing. **[inferred]**

### 3.2 List the current env vars, names only

> ⚠️ Do **not** run `gcloud run services describe` without `--format`. The default output prints every env var **value**, including the Supabase, Ark, Slack and admin secrets, into your terminal and scrollback.

```bash
# Names only (the spec's step 6 command). Expect exactly these 7:
# ARK_API_KEY SUPABASE_URL SUPABASE_ANON_KEY SUPABASE_DB_URL
# SUPABASE_SERVICE_ROLE_KEY SLACK_WEBHOOK_URL ADMIN_API_KEY
gcloud run services describe $SERVICE --region $REGION \
  --format="value(spec.template.spec.containers[0].env[].name)"
```

Check whether any of them already come from Secret Manager instead of a plain value. This prints each name and its kind, never the value. **[inferred: extra check; the spec says all 7 are plain]**

```bash
gcloud run services describe $SERVICE --region $REGION --format=json \
| python -c "import sys,json; env=json.load(sys.stdin)['spec']['template']['spec']['containers'][0].get('env',[]); [print(e['name'], 'secret-ref' if 'valueFrom' in e else 'plain') for e in env]; print('count:', len(env))"
```

Expected: 7 names, all `plain`, `count: 7`. If any shows `secret-ref`, Secret Manager is in use after all: stop and update the plan (see 4.3).

Also note: `CHAT_API_KEY`, `SESSION_TOKEN_SECRET`, `TRUSTED_PROXY_HOPS` and `CORS_ALLOWED_ORIGINS` must **not** be listed yet. If any of them is, someone already started this rollout (or set CORS on purpose). Stop and check.

### 3.3 Confirm master's CI is green

```bash
gh run list --repo EnZa666/rag-demo --branch master --workflow CI --limit 3
```

The top row must be `completed  success` for the commit you will deploy. At the time of writing, that is `b4502fa` "Merge pull request #23 …" (CI passed 2026-11-27, 11:56 Paris time). You can also check the Actions tab on GitHub. (When this runbook was first written, the target was `7fd108d`, "Merge pull request #12"; that is no longer the commit to deploy.)

### 3.4 Confirm which commit will be built

`gcloud builds submit … .` uploads your **local working directory**, not GitHub's `master`. Make sure that directory is exactly the commit you checked in 3.3. **[inferred: the spec does not say this]**

```bash
git fetch origin
git switch master
git pull --ff-only
git status --porcelain          # must print nothing (no local changes, no stray files)
git rev-parse HEAD              # must equal the commit whose CI is green (b4502fa… at time of writing)
git log --oneline -1
DEPLOY_COMMIT=$(git rev-parse HEAD)
```

Check the commit includes the auth tickets, the widget work, the origin check and the rate-limit fix:

```bash
git log --oneline -60 | grep -oE "PER-(8|9|10|11|14|15|16|17|18|19|20|21|22)\b" | sort -u -t- -k2n | tr '\n' ' '
# expect: PER-8 PER-9 PER-10 PER-11 PER-14 PER-15 PER-16 PER-17 PER-18 PER-19 PER-20 PER-21 PER-22
grep "^CMD" deploy/Dockerfile | grep -c -- "--proxy-headers"   # 1
ls static/widget/rag-widget.js static/sample.html       # both exist
ls static/index.html static/widget.js 2>&1 | grep -c "No such file"   # 2 (old chat gone)
```

The ticket's warning applies: **do not deploy a commit between PER-8 and PER-11**. Only `b4502fa` or later. (`7fd108d`, the original target, would deploy the API auth without the widget, the origin check or the rate-limit fix.)

Note: there is no `.gcloudignore`, so gcloud uses `.gitignore` to decide what to upload. `.env` is in `.gitignore`, and the Dockerfile only copies `src/`, `static/`, `config/`, `main.py`, `pyproject.toml` and `README.md`, so no local secret reaches the image. **[inferred: gcloud's default `.gitignore` handling]**

### 3.5 Confirm the service runs at most one instance (for the rate-limit test)

Read-only. The limits are kept in memory per instance, so with more than one instance the 11-request test in 6.8 may not reach `429` on the instance that serves it.

```bash
gcloud run services describe $SERVICE --region $REGION --format=json \
| python -c "import sys,json; a=json.load(sys.stdin)['spec']['template']['metadata'].get('annotations',{}); print('maxScale:', a.get('autoscaling.knative.dev/maxScale','(not set)'))"
```

Expected: `maxScale: 1`. If it is higher or not set, **do not change it in this deploy**; just note it, and treat a missing `429` in 6.8 as inconclusive rather than a failure. **[inferred: Cloud Run annotation name]**

---

## 4. Generate the secrets (spec step 2)

### 4.1 Rules from the code

* `CHAT_API_KEY`: required, any non-empty string. Compared in constant time.
* `SESSION_TOKEN_SECRET`: required, **at least 32 bytes** (`MIN_SESSION_TOKEN_SECRET_BYTES = 32` in `src/config.py`), otherwise the container fails to start.
* Both are passed in one `--update-env-vars NAME=value,NAME=value` list, so a value must **not contain a comma**. **[inferred: gcloud list syntax]**

### 4.2 Generate them without printing them

Use **one** of these. Both give 64 characters with no commas, well over 32 bytes.

```bash
# The ticket's command (64 URL-safe characters). Use `py` instead of `python` if needed on Windows.
CHAT_API_KEY=$(python -c "import secrets; print(secrets.token_urlsafe(48))")
SESSION_TOKEN_SECRET=$(python -c "import secrets; print(secrets.token_urlsafe(48))")

# Or, with openssl (64 hex characters = 32 random bytes)  [inferred alternative]
CHAT_API_KEY=$(openssl rand -hex 32)
SESSION_TOKEN_SECRET=$(openssl rand -hex 32)
```

Check the lengths without showing the values:

```bash
echo ${#CHAT_API_KEY} ${#SESSION_TOKEN_SECRET}     # both must be 64
```

Why this is safe in shell history: history records the command text, `CHAT_API_KEY=$(…)`, not the generated value. Later commands reference `$CHAT_API_KEY`, so history stores the variable name only. **[inferred]**

### 4.3 Store them

* **Secret Manager: not used.** The spec's "Current GCP setup" says the API is not enabled, the spec chose plain env vars on purpose (Decisions table), and the ticket puts the Secret Manager move out of scope. Follow the ticket: plain env vars via `--update-env-vars`. Do **not** use `--update-secrets` in this rollout.
  * If 3.2 showed `secret-ref` entries, the setup has changed since the spec was written. Stop and decide with the ticket owner before going on.
* **Password manager:** save both values now. You need `CHAT_API_KEY` again for every eval run. To copy without printing **[inferred]**:

  ```bash
  printf %s "$CHAT_API_KEY" | clip            # Git Bash on Windows (pbcopy on macOS)
  # paste into the password manager entry "rag-demo prod CHAT_API_KEY", then:
  printf %s "$SESSION_TOKEN_SECRET" | clip
  # paste into "rag-demo prod SESSION_TOKEN_SECRET", then clear the clipboard:
  printf '' | clip
  ```

### 4.4 Never expose a secret

* Do not `echo` the values, and do not run `set -x`.
* Do not add `--log-http` or `--verbosity=debug` to any gcloud command in this runbook.
* Do not run `gcloud run services describe` / `revisions describe` without a `--format` that excludes values (see 3.2).
* Do not paste a value into Linear, GitHub, Slack, chat with an AI assistant, commit messages, or screenshots.
* If a value leaks anyway, rotate it (section 8.2).

Caveat **[inferred]**: values passed on a command line (`--update-env-vars …=$CHAT_API_KEY`, `curl -H "Authorization: Bearer $CHAT_API_KEY"`) are visible to other processes on your machine while the command runs. That is acceptable on your own workstation. Do not run this on a shared host.

### 4.5 The two non-secret settings

**`TRUSTED_PROXY_HOPS=1`.** Not a secret. On Cloud Run, Google's front end is the one proxy that appends the visitor's address to `X-Forwarded-For`, so 1 makes the rate-limit key the visitor's IP (`ARCHITECTURE.md` §5, `.env.example`). Use exactly `1`: anything but a whole number 0–5 stops the container from starting. Add one per extra proxy only if a client later puts its own reverse proxy in front of this service (not the case for this deploy).

> **Decision box: `CORS_ALLOWED_ORIGINS` — leave it UNSET for this deploy.**
>
> * **Why unset:** the sample page (`/`), the widget bundle (`/widget/…`) and the API (`/auth/session`, `/chat`, `/ws`) are all served by this one Cloud Run service, so the widget's calls are same-origin. Same-origin needs no CORS headers, and `/ws` always accepts the service's own origin. Empty means "same-origin only": no CORS headers are sent at all.
> * **When to set it:** only when a client hosts the widget page on **another origin** that calls this service directly (the "API on a subdomain" setup in [`docs/embedding.md`](../embedding.md#hosting-setups), for example `https://www.client.com` calling `https://api.client.com`). With a reverse proxy that keeps `Host` and sets `X-Forwarded-Proto`, the widget is same-origin again and it stays unset ([`docs/embedding.md` "Hosting setups"](../embedding.md#hosting-setups)).
> * **Format** (`parse_cors_allowed_origins` in `src/config.py`): a comma-separated list of exact origins, `scheme://host[:port]`, `http` or `https` only, for example `https://www.client.com,https://client.com`. **`*` is rejected. Paths (even a trailing `/`), queries, fragments and `user@` credentials are rejected.** A bad value makes the app fail at start-up (`ValueError`), so a bad deploy never becomes Ready and traffic stays on the old revision.
> * **How, later:** a separate change with `--update-env-vars CORS_ALLOWED_ORIGINS=…`. Because the value contains commas, use gcloud's alternate delimiter: `--update-env-vars '^;^CORS_ALLOWED_ORIGINS=https://www.client.com,https://client.com'` **[inferred: gcloud escaping syntax]**. Setting it adds an 11th env var.

---

## 5. Build and deploy

### Step 4 (spec): build and push the image

> ⚠️ **Updated for PER-44.** This step used to read the digest from `:latest` and cross-check it with `gcloud builds list --limit=1`. Don't: on 2026-11-29 gcloud was missing from the PATH, `builds submit` never ran, and `builds list --limit=1` returned the **previous** build, so a stale image was deployed. Take the digest from **your** build's ID, as below, or let `scripts/deploy.ps1` do this whole step (section 12).

Run from a clean clone or worktree at `origin/master` (3.4), never from a folder with local work:

```bash
set -e   # stop at the first failed command
command -v gcloud >/dev/null || { echo "gcloud is not on the PATH"; exit 1; }
DEPLOY_COMMIT=$(git rev-parse HEAD)
BUILD_ID=$(gcloud builds submit --config cloudbuild.yaml \
  --substitutions=_BUILD_COMMIT=$DEPLOY_COMMIT --async --format="value(id)" .)
echo "BUILD_ID=$BUILD_ID"
# Wait until it is done; it must end SUCCESS.
while :; do
  STATUS=$(gcloud builds describe $BUILD_ID --format="value(status)"); echo "$STATUS"
  case $STATUS in QUEUED|PENDING|WORKING) sleep 10;; *) break;; esac
done
[ "$STATUS" = SUCCESS ] || { echo "build $BUILD_ID: $STATUS, stop"; exit 1; }
DIGEST=$(gcloud builds describe $BUILD_ID --format="value(results.images[0].digest)")
echo "DIGEST=$DIGEST"                                  # sha256:…  (not secret)
```

`_BUILD_COMMIT` puts the commit into the image, so `/health` reports it (PER-44). Write `DEPLOY_COMMIT`, `BUILD_ID` and `DIGEST` in your deploy notes.

Alternatively, if the right image is already in Artifact Registry, skip the build and set `DIGEST` to that image's `sha256:…` digest. Make sure it was built from `b4502fa` or later (an image built from `7fd108d` lacks the widget, the origin check and `TRUSTED_PROXY_HOPS`).

### Step 5 (spec): deploy the image and the three env vars in one command

> ## ⚠️ `--update-env-vars` ONLY. NEVER `--set-env-vars`.
>
> `--set-env-vars` **replaces the whole list**. It would delete `ARK_API_KEY`, the four `SUPABASE_*` values, `SLACK_WEBHOOK_URL` and `ADMIN_API_KEY`. The new revision would then fail to start (missing Supabase vars) or, worse, run without Ark/Slack. Also do not use `--env-vars-file`, `--clear-env-vars` or `--remove-env-vars` in this rollout.

The ticket requires the image and both secrets in **one** `gcloud run deploy`, so the new code never runs without them. `TRUSTED_PROXY_HOPS=1` goes in the same command, so per-visitor limits are on from the first request. `CORS_ALLOWED_ORIGINS` is **not** passed (4.5). Two ways to do that:

**Option A, recommended: deploy with no traffic, smoke-test a tagged URL, then shift. [inferred; compatible with the ticket]**

This is still a single `gcloud run deploy` with the image and the env vars, as the ticket requires. It only adds a test step before users see the change.

```bash
gcloud run deploy $SERVICE --region $REGION \
  --image $IMAGE@$DIGEST \
  --update-env-vars CHAT_API_KEY=$CHAT_API_KEY,SESSION_TOKEN_SECRET=$SESSION_TOKEN_SECRET,TRUSTED_PROXY_HOPS=1 \
  --no-traffic \
  --tag per12
```

* If the revision fails to become Ready, the command fails and nothing changes for users. Check the revision's logs (`gcloud logging read 'resource.type="cloud_run_revision" AND resource.labels.service_name="rag-demo" AND severity>=ERROR' --limit 20 --freshness=15m`). A `ValueError` about `CHAT_API_KEY` / `SESSION_TOKEN_SECRET` means the vars did not get through; one about `TRUSTED_PROXY_HOPS` means its value is not `1`; one about `CORS_ALLOWED_ORIGINS` means it was set (it should not be).
* Get the new revision name and the tag URL:

  ```bash
  NEW_REVISION=$(gcloud run services describe $SERVICE --region $REGION \
    --format="value(status.latestCreatedRevisionName)")
  TAG_URL=$(gcloud run services describe $SERVICE --region $REGION \
    --format="value(status.traffic[].url)" | tr ';' '\n' | grep -- 'per12---')
  echo "$NEW_REVISION $TAG_URL"
  ```

  The tag URL looks like `https://per12---rag-demo-<SERVICE_HASH>-uc.a.run.app`.
* Run section 6 checks 6.1–6.6 against `URL=$TAG_URL`. All must pass. (The widget on the tag URL is same-origin with the tag URL, so 6.5 works there too.)
* Then send all traffic to the new revision and make the service follow the latest revision again:

  ```bash
  gcloud run services update-traffic $SERVICE --region $REGION --to-latest
  ```

* Run section 6 again with `URL=` the main service URL, including 6.7 (keep-alive) and 6.8 (rate limits).
* Optional cleanup once done: `gcloud run services update-traffic $SERVICE --region $REGION --remove-tags per12`.

**Option B: the spec's command as written (traffic moves immediately when Ready).**

```bash
gcloud run deploy $SERVICE --region $REGION \
  --image $IMAGE@$DIGEST \
  --update-env-vars CHAT_API_KEY=$CHAT_API_KEY,SESSION_TOKEN_SECRET=$SESSION_TOKEN_SECRET,TRUSTED_PROXY_HOPS=1
```

Then run all of section 6 against the main URL.

### Step 6 (spec): check the service has all 10 env vars

```bash
gcloud run services describe $SERVICE --region $REGION \
  --format="value(spec.template.spec.containers[0].env[].name)"
```

Expected: the 7 names from 3.2 **plus** `CHAT_API_KEY`, `SESSION_TOKEN_SECRET` and `TRUSTED_PROXY_HOPS`, **10 in total**, and **no** `CORS_ALLOWED_ORIGINS`. For the count and a plain/secret check without values, re-run the `python` one-liner from 3.2: expect `count: 10`, all `plain`.

Why 10 (it was 9 when this runbook targeted `7fd108d`):

| | Count |
|---|---|
| Existing on the service (3.2): `ARK_API_KEY`, `SUPABASE_URL`, `SUPABASE_ANON_KEY`, `SUPABASE_DB_URL`, `SUPABASE_SERVICE_ROLE_KEY`, `SLACK_WEBHOOK_URL`, `ADMIN_API_KEY` | 7 |
| Added for API auth (required by `load_config()`): `CHAT_API_KEY`, `SESSION_TOKEN_SECRET` | +2 |
| Added for per-visitor rate limits (PER-22): `TRUSTED_PROXY_HOPS=1` | +1 |
| `CORS_ALLOWED_ORIGINS`: not set, same-origin deploy (4.5) | +0 |
| `PORT`: set by Cloud Run itself (the Dockerfile's `ENV PORT` is in the image), never listed in the service's env | +0 |
| **Total** | **10** |

Also confirm the value of the one non-secret var (safe to print):

```bash
gcloud run services describe $SERVICE --region $REGION --format=json \
| python -c "import sys,json; env=json.load(sys.stdin)['spec']['template']['spec']['containers'][0].get('env',[]); print([e.get('value') for e in env if e['name']=='TRUSTED_PROXY_HOPS'])"
# expect ['1']
```

Also confirm the image:

```bash
gcloud run revisions describe $NEW_REVISION --region $REGION --format="value(status.imageDigest)"   # equals $DIGEST
```

(With option B, set `NEW_REVISION` as in option A first.)

Note: `ARCHITECTURE.md` speaks of "seven required variables". That is a **different** set of seven (the four `SUPABASE_*`, `ADMIN_API_KEY`, `CHAT_API_KEY`, `SESSION_TOKEN_SECRET`, which `load_config()` enforces). `ARK_API_KEY` and `SLACK_WEBHOOK_URL` are optional to `load_config()` but the service needs them at runtime; `TRUSTED_PROXY_HOPS` is optional to `load_config()` but needed on Cloud Run. The target on Cloud Run is the **10** listed above. (PER-12's "Done when" still says 9; it predates PER-22. See section 11.)

---

## 6. Verification (AC-15, the PER-10/PER-11 paths, the widget's AC-17, the PER-15 origin check and PER-22)

| Check | What | Re-confirmed on `b4502fa` |
|---|---|---|
| 6.1–6.3 | `/health`, `/chat`, `/auth/session` (API auth) | Unchanged by the widget work. `/auth/session` and `/chat` now key their limits on `TRUSTED_PROXY_HOPS`; the expected codes are the same. `pytest` covers them on `b4502fa`. |
| 6.4 | `/ws` auth (`ws_smoke.py` a–f) **+ new case g, the `/ws` `Origin` check** | Run locally against `b4502fa` with stubs: all pass (see the results table in 6.4). |
| 6.5 | **New:** the launcher on `/`, desktop and 375 × 667 (PER-20 AC-17), panel states, no requests while closed | Replaces the old full-page widget check. |
| 6.6 | **10** env vars (was 9) | |
| 6.7 | Keep-alive `200` | Unchanged. |
| 6.8 | **New:** per-visitor rate limits (PER-22): key source and the 11th-request `429` | The 429 behaviour was run locally against `b4502fa`; the log line was found **not** to be emitted at `INFO`; the logging fix makes it a `WARNING`, verified on stderr (see 6.8). |

Set the target URL first:

```bash
URL=$TAG_URL      # option A, before the traffic shift
# or
URL=$(gcloud run services describe $SERVICE --region $REGION --format="value(status.url)")
WSURL="wss://${URL#https://}"
SID="smoke-$(date +%s)"             # session_id: 1–128 chars from [A-Za-z0-9-]
```

These checks send real questions, so they run the LLM (a few cents of Ark quota) and write checkpoints under the `smoke-…` session ids. **[inferred]**

### 6.1 `/health` is OK and leaks no error detail (PER-9)

```bash
curl -s "$URL/health"                 # expect {"status":"ok","db":"ok"}
curl -s "$URL/health" | grep -c detail   # expect 0
```

`{"status":"ok","db":"error"}` (still no `detail`) means the app is up but the DB is not. Investigate before shifting traffic.

### 6.2 `POST /chat` without a credential → 401; with the key → 200 (AC-15, PER-8)

```bash
curl -s -o /dev/null -w "%{http_code}\n" -X POST "$URL/chat" \
  -H "Content-Type: application/json" -d '{"query":"hi"}'                       # 401

curl -s -D - -o /dev/null -X POST "$URL/chat" \
  -H "Content-Type: application/json" -d '{"query":"hi"}' | grep -i www-authenticate   # WWW-Authenticate: Bearer

curl -s -o /dev/null -w "%{http_code}\n" -X POST "$URL/chat" \
  -H "Authorization: Bearer wrong-key" \
  -H "Content-Type: application/json" -d '{"query":"hi"}'                       # 401

curl -s -o /dev/null -w "%{http_code}\n" -X POST "$URL/chat" \
  -H "Authorization: Bearer $CHAT_API_KEY" \
  -H "Content-Type: application/json" -d '{"query":"hi"}'                       # 200
```

### 6.3 `POST /auth/session` → token; `/chat` with that token and the matching `session_id` → 200 (PER-10) [differs from ticket: the spec mints a token but never uses it]

```bash
TOKEN=$(curl -s -X POST "$URL/auth/session" \
  -H "Content-Type: application/json" -d "{\"session_id\":\"$SID\"}" \
  | python -c "import sys,json; d=json.load(sys.stdin); print(d['token'])")
echo ${#TOKEN}          # non-zero length; do not print the token itself

# Matching session_id → 200
curl -s -o /dev/null -w "%{http_code}\n" -X POST "$URL/chat" \
  -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
  -d "{\"query\":\"How do I reset my password?\",\"session_id\":\"$SID\"}"     # 200

# Different session_id → 401 (token is bound to $SID)
curl -s -o /dev/null -w "%{http_code}\n" -X POST "$URL/chat" \
  -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
  -d '{"query":"hi","session_id":"some-other-session"}'                          # 401

# Empty session_id with a token → 401
curl -s -o /dev/null -w "%{http_code}\n" -X POST "$URL/chat" \
  -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
  -d '{"query":"hi"}'                                                            # 401
```

Note: `POST /auth/session` is limited to 10 requests per minute per IP (per visitor IP, with `TRUSTED_PROXY_HOPS=1`). Running these checks many times in a row can give `429`; wait a minute. The widget (6.5) also calls it once per (re)connect.

### 6.4 `/ws` refuses no token, accepts the bearer subprotocol with a token (PER-11), and checks `Origin` (PER-15) [differs from ticket: neither the ticket nor the spec's steps test `/ws`]

One self-contained Python script, `ws_smoke.py`, runs every `/ws` case and prints `PASS`, `FAIL` or `SKIPPED` for each, with the observed HTTP status or close code. **[inferred: script written for this runbook, not in the repo]** Case g (the `Origin` check) was added for `b4502fa`; a–f are unchanged.

| Case | What it does | Expected |
|---|---|---|
| a | Handshake with no subprotocol | refused, `HTTP 403` |
| b | Token for `$SID`, on `/ws/$SID-other` | refused, `HTTP 403` |
| c | Token for `$SID`, on `/ws/$SID`; sends one question | accepted with subprotocol `bearer`; one answer |
| d | `CHAT_API_KEY` instead of a token; sends one question | accepted with `bearer`; one answer |
| e | **Opt-in** (`--expiry`). Holds a socket open past the token's expiry, sends a message (e1), then reconnects with the expired token (e2) | e1: close `4401`; e2: `HTTP 403`. Without the flag: `SKIPPED` |
| f | Error text is generic. On production: passive (see below) | `PASS` if a server error happened and the reply was only the generic text; `SKIPPED` if no error happened |
| g1 | **Origin (PER-15).** Handshake with `Origin: https://origin-check.invalid` and the valid `CHAT_API_KEY` | refused, `HTTP 403` (only the Origin can cause it, since the key is valid) |
| g2 | **Origin (PER-15).** Handshake with `Origin: $URL` (the service's own origin) and the token for `$SID`; **no question sent** | accepted with `bearer` |

What it costs and touches:

* **One** `POST /auth/session` call (the token is reused for b, c, e and g2). That endpoint allows 10 calls per minute per IP. On `429` the script stops with `SETUP ERROR: … Wait 60 s, then run the script again.` and exit code 2.
* **Two real questions** to production: one in c and one in d, each the short question `How do I reset my password?`. They run the LLM twice (a few cents of Ark quota) and write checkpoints under `$SID`. Case e's message is refused before the LLM runs, and g sends no message, so they cost nothing.
* It never prints `CHAT_API_KEY` or a token. The key is read **only** from the environment, never from an argument. Every output line goes through a filter that replaces the key and the token with `<redacted>`, and the script never prints a traceback: an unexpected error prints only its type and the filtered message.

**Save it outside the repo** (a stray file in the checkout would break the clean-checkout check in 3.4 and could be uploaded by `gcloud builds submit`). In Git Bash, `/tmp` is your Windows temp folder:

```bash
cat > /tmp/ws_smoke.py <<'EOF'
"""PER-12 runbook 6.4: smoke-check the auth on WS /ws/{session_id} (PER-11).

Inputs (never put the key on the command line):
  URL           --url or $URL   https://... (or http://... locally); no trailing path
  SID           --sid or $SID   session_id, 1-128 chars from [A-Za-z0-9-]; default smoke-ws-<epoch>
  CHAT_API_KEY  environment only

Cases: a no credential -> 403; b token for another session_id -> 403;
c token for SID -> 'bearer' + answer; d API key -> 'bearer' + answer;
e (opt-in --expiry) token expiry -> close 4401, then handshake 403;
f error text is generic (passive on production; forced only with
--expect-server-error, LOCAL ONLY);
g Origin check (PER-15): g1 a foreign Origin with a valid key -> 403;
g2 the service's own Origin with the token -> 'bearer' (no question sent).

Calls POST /auth/session once. Sends 2 real questions (cases c and d).
Never prints CHAT_API_KEY or tokens, not even in error messages.
Exit: 0 = every non-skipped case passed, 1 = a case failed, 2 = setup error.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import logging
import os
import re
import sys
import time
import urllib.error
import urllib.request
from email.utils import parsedate_to_datetime

try:
    import websockets
    from websockets.exceptions import ConnectionClosed
except ImportError:
    print("The 'websockets' package is missing. Run this script with\n"
          "  uv run --no-project --with websockets python ws_smoke.py\n"
          "or install it first: pip install websockets")
    sys.exit(2)

# Must match WS_ERROR_ANSWER in src/api/app.py.
GENERIC_ERROR = "Sorry, something went wrong. Please try again."
# Text that would mean internals leaked into a reply.
LEAK_MARKERS = ("Traceback", 'File "', "psycopg", "postgresql://", "postgres://", "sqlalchemy")
QUESTION = "How do I reset my password?"
CORPUS = "customer_support"
# Never a real site (.invalid is reserved), so it is never in CORS_ALLOWED_ORIGINS.
FOREIGN_ORIGIN = "https://origin-check.invalid"
OPEN_TIMEOUT = 20
ANSWER_TIMEOUT = 120
EXPIRY_MARGIN = 5
SID_RE = re.compile(r"^[A-Za-z0-9-]{1,128}$")

_SECRETS: list[str] = []
_results: list[tuple[str, str, str]] = []


class SetupError(Exception):
    pass


def redact(text: str) -> str:
    for secret in _SECRETS:
        if secret:
            text = text.replace(secret, "<redacted>")
    return text


def say(*parts: object) -> None:
    print(redact(" ".join(str(p) for p in parts)), flush=True)


def record(case: str, status: str, detail: str) -> None:
    _results.append((case, status, detail))
    say(f"[{status}] {case}: {detail}")


def http_status(exc: BaseException) -> int | None:
    """HTTP status of a refused handshake (websockets >= 14 and legacy API)."""
    response = getattr(exc, "response", None)
    code = getattr(response, "status_code", None) or getattr(exc, "status_code", None)
    return int(code) if code else None


def describe(exc: BaseException) -> str:
    code = http_status(exc)
    return f"HTTP {code}" if code else type(exc).__name__


def mint_token(http_url: str, sid: str) -> tuple[str, int, float]:
    """POST /auth/session once. Return (token, expires_at, server clock - local clock)."""
    req = urllib.request.Request(
        f"{http_url}/auth/session",
        data=json.dumps({"session_id": sid}).encode(),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            body = json.load(resp)
            date = resp.headers.get("Date")
    except urllib.error.HTTPError as exc:
        if exc.code == 429:
            raise SetupError("POST /auth/session returned 429: the limit is 10 per minute "
                             "per IP. Wait 60 s, then run the script again.") from None
        raise SetupError(f"POST /auth/session returned HTTP {exc.code}") from None
    except (urllib.error.URLError, OSError) as exc:
        raise SetupError(f"cannot reach {http_url}: {type(exc).__name__}") from None
    except ValueError:
        raise SetupError("POST /auth/session did not return JSON") from None
    token = body.get("token") if isinstance(body, dict) else None
    if not token or "expires_at" not in body:
        raise SetupError("POST /auth/session returned no token")
    _SECRETS.append(token)
    skew = 0.0
    if date:
        try:
            skew = parsedate_to_datetime(date).timestamp() - time.time()
        except (TypeError, ValueError):
            pass
    return token, int(body["expires_at"]), skew


async def expect_refused(case: str, url: str, subprotocols: list[str] | None,
                         origin: str | None = None) -> None:
    try:
        async with websockets.connect(url, subprotocols=subprotocols, origin=origin,
                                      open_timeout=OPEN_TIMEOUT) as conn:
            record(case, "FAIL", f"accepted (subprotocol {conn.subprotocol!r}); expected HTTP 403")
    except Exception as exc:
        observed = describe(exc)
        record(case, "PASS" if observed == "HTTP 403" else "FAIL",
               f"refused with {observed}" + ("" if observed == "HTTP 403" else "; expected HTTP 403"))


async def expect_answer(case: str, url: str, credential: str, expect_error: bool) -> str | None:
    """Connect with ["bearer", credential], ask one question. Return the raw reply."""
    try:
        async with websockets.connect(url, subprotocols=["bearer", credential],
                                      open_timeout=OPEN_TIMEOUT) as conn:
            if conn.subprotocol != "bearer":
                record(case, "FAIL", f"accepted but echoed subprotocol {conn.subprotocol!r}, not 'bearer'")
                return None
            await conn.send(json.dumps({"query": QUESTION, "corpus_id": CORPUS}))
            raw = await asyncio.wait_for(conn.recv(), ANSWER_TIMEOUT)
    except asyncio.TimeoutError:
        record(case, "FAIL", f"accepted, but no reply within {ANSWER_TIMEOUT} s")
        return None
    except ConnectionClosed as exc:
        code = getattr(getattr(exc, "rcvd", None), "code", None)
        record(case, "FAIL", f"connection closed with code {code} before a reply")
        return None
    except Exception as exc:
        record(case, "FAIL", f"refused with {describe(exc)}; expected 'bearer' and an answer")
        return None
    try:
        reply = json.loads(raw)
        answer = reply.get("answer")
    except (ValueError, AttributeError):
        record(case, "FAIL", "accepted with 'bearer', but the reply is not a JSON object")
        return raw if isinstance(raw, str) else None
    if not isinstance(answer, str) or not answer:
        record(case, "FAIL", "accepted with 'bearer', but the reply has no answer")
    elif answer == GENERIC_ERROR:
        if expect_error:
            record(case, "PASS", "accepted with 'bearer'; generic error reply received (forced error)")
        else:
            record(case, "FAIL", "accepted with 'bearer', but the server failed (generic error reply; see case f and the logs)")
    elif expect_error:
        record(case, "FAIL", "accepted with 'bearer', but the reply is not the generic error text (see case f)")
    else:
        record(case, "PASS", f"accepted with 'bearer'; one message answered ({len(answer)} chars, "
                             f"refusal={reply.get('refusal')}, escalated={reply.get('escalated')})")
    return raw


def check_errors(replies: list[str], expect_error: bool) -> None:
    case = "f  error text is generic"
    leaky = sorted({m for raw in replies for m in LEAK_MARKERS if m in raw})
    errors = []
    for raw in replies:
        try:
            if json.loads(raw).get("answer") == GENERIC_ERROR:
                errors.append(json.loads(raw))
        except (ValueError, AttributeError):
            pass
    if leaky:
        record(case, "FAIL", f"a reply contains internal error text (markers: {', '.join(leaky)})")
    elif expect_error:
        clean = len(errors) == len(replies) == 2 and all(
            e.get("citations") == [] and e.get("request_id") == "" for e in errors)
        record(case, "PASS" if clean else "FAIL",
               f"{len(errors)} of 2 replies were exactly the generic text, no internals"
               + ("" if clean else "; expected 2 of 2"))
    elif errors:
        record(case, "PASS", f"a server error happened in {len(errors)} reply(ies); the client got only the generic text")
    else:
        record(case, "SKIPPED", "no server error happened, so there was no error text to check "
                                "(forcing one is local-only: --expect-server-error)")


async def check_origin(ws_base: str, http_url: str, sid: str, token: str, key: str) -> None:
    """Case g (PER-15). g1 sends a valid key, so only the Origin can cause the 403."""
    url = f"{ws_base}/ws/{sid}"
    await expect_refused("g1 foreign Origin + valid key -> 403", url, ["bearer", key],
                         origin=FOREIGN_ORIGIN)
    case = "g2 own Origin + token -> bearer"
    try:
        async with websockets.connect(url, subprotocols=["bearer", token], origin=http_url,
                                      open_timeout=OPEN_TIMEOUT) as conn:
            ok = conn.subprotocol == "bearer"
            record(case, "PASS" if ok else "FAIL",
                   f"accepted with subprotocol {conn.subprotocol!r} for Origin {http_url}"
                   + ("" if ok else "; expected 'bearer'"))
    except Exception as exc:
        record(case, "FAIL", f"refused with {describe(exc)} for Origin {http_url}; "
                             "same-origin must be accepted (see 6.4, case g)")


async def check_expiry(ws_base: str, sid: str, token: str, expires_at: int, skew: float) -> None:
    case1, case2 = "e1 held socket after expiry -> 4401", "e2 expired token handshake -> 403"
    url = f"{ws_base}/ws/{sid}"
    conn = None
    try:
        conn = await websockets.connect(url, subprotocols=["bearer", token], open_timeout=OPEN_TIMEOUT)
    except Exception as exc:
        record(case1, "FAIL", f"refused with {describe(exc)} before the token expired")
    opened = time.time()
    wait = max(0.0, expires_at - (time.time() + skew) + EXPIRY_MARGIN)
    say(f"... case e: waiting {wait:.0f} s until the token has expired (Ctrl-C aborts)")
    if conn is not None:
        try:
            await asyncio.wait_for(conn.wait_closed(), timeout=wait)
            closed_early = True
        except asyncio.TimeoutError:
            closed_early = False
        if closed_early:
            code, held = conn.close_code, time.time() - opened
            if code == 4401:
                record(case1, "FAIL", f"closed with 4401 after {held:.0f} s, before the token expired")
            else:
                record(case1, "SKIPPED", f"inconclusive: the server or platform closed the socket after "
                                         f"{held:.0f} s with code {code}, before the token expired (on Cloud "
                                         f"Run, the request timeout ends WebSockets). 4401 not observable here")
            await asyncio.sleep(max(0.0, expires_at - (time.time() + skew) + EXPIRY_MARGIN))
        else:
            try:
                await conn.send(json.dumps({"query": QUESTION, "corpus_id": CORPUS}))
                await asyncio.wait_for(conn.recv(), 30)
                record(case1, "FAIL", "the server answered a message sent with an expired token")
            except ConnectionClosed:
                code = conn.close_code
                record(case1, "PASS" if code == 4401 else "FAIL",
                       f"closed with code {code}" + ("" if code == 4401 else "; expected 4401"))
            except asyncio.TimeoutError:
                record(case1, "FAIL", "no reply and no close within 30 s; expected close 4401")
            finally:
                await conn.close()
    else:
        await asyncio.sleep(wait)
    await expect_refused(case2, url, ["bearer", token])


async def run(args: argparse.Namespace, key: str) -> None:
    asyncio.get_running_loop().set_exception_handler(
        lambda loop, ctx: say("asyncio:", ctx.get("message", "error")))
    http_url = args.url
    ws_base = "wss://" + http_url[len("https://"):] if http_url.startswith("https://") \
        else "ws://" + http_url[len("http://"):]
    sid, other = args.sid, (args.sid[:120] + "-other")

    say(f"Target {http_url}  session_id {sid}  websockets {websockets.__version__}")
    token, expires_at, skew = mint_token(http_url, sid)
    ttl = expires_at - (time.time() + skew)
    say(f"Got a session token from POST /auth/session (1 call); it expires in about {ttl:.0f} s")
    if args.expiry:
        say(f"Case e enabled: it runs last and waits about {ttl + EXPIRY_MARGIN:.0f} s")
    if args.expect_server_error:
        say("LOCAL ONLY: --expect-server-error set; c and d must get the generic error reply")

    await expect_refused("a  no credential -> 403", f"{ws_base}/ws/{sid}", None)
    await expect_refused("b  token for another session_id -> 403", f"{ws_base}/ws/{other}", ["bearer", token])
    replies = []
    for case, cred in (("c  token for SID -> bearer + answer", token),
                       ("d  API key -> bearer + answer", key)):
        raw = await expect_answer(case, f"{ws_base}/ws/{sid}", cred, args.expect_server_error)
        if raw is not None:
            replies.append(raw)
    check_errors(replies, args.expect_server_error)
    await check_origin(ws_base, http_url, sid, token, key)
    if args.expiry:
        await check_expiry(ws_base, sid, token, expires_at, skew)
    else:
        record("e  token expiry -> 4401", "SKIPPED",
               f"opt-in; rerun with --expiry (waits about {ttl + EXPIRY_MARGIN:.0f} s)")


def main() -> int:
    logging.getLogger("websockets").disabled = True
    ap = argparse.ArgumentParser(description="PER-12 6.4: check auth on WS /ws (reads CHAT_API_KEY from the environment)")
    ap.add_argument("--url", default=os.environ.get("URL", ""), help="service URL (default: $URL)")
    ap.add_argument("--sid", default=os.environ.get("SID") or f"smoke-ws-{int(time.time())}",
                    help="session_id (default: $SID, else smoke-ws-<epoch>)")
    ap.add_argument("--expiry", action="store_true", help="run case e: wait just past the token lifetime")
    ap.add_argument("--expect-server-error", action="store_true",
                    help="LOCAL ONLY: the server is set up to fail; c and d must get the generic error")
    args = ap.parse_args()

    key = os.environ.get("CHAT_API_KEY", "")
    if not key:
        raise SetupError("CHAT_API_KEY is not set. Export it first; it is never read from arguments.")
    _SECRETS.append(key)
    args.url = args.url.strip().rstrip("/")
    if not re.match(r"^https?://[^/\s]+$", args.url):
        raise SetupError("set URL (or --url) to the service URL, e.g. https://rag-demo-....run.app")
    if not SID_RE.match(args.sid):
        raise SetupError("SID must be 1-128 characters from [A-Za-z0-9-]")

    asyncio.run(run(args, key))
    failed = [r for r in _results if r[1] == "FAIL"]
    counts = {s: sum(1 for r in _results if r[1] == s) for s in ("PASS", "FAIL", "SKIPPED")}
    say(f"Summary: {counts['PASS']} passed, {counts['FAIL']} failed, {counts['SKIPPED']} skipped")
    return 1 if failed else 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except SetupError as exc:
        say(f"SETUP ERROR: {exc}")
        sys.exit(2)
    except KeyboardInterrupt:
        say("Interrupted.")
        sys.exit(130)
    except Exception as exc:  # never show a traceback: it could hold a credential
        say(f"UNEXPECTED ERROR: {type(exc).__name__}: {exc}")
        sys.exit(2)
EOF
```

**Run it** (uses `URL` and `SID` from the top of section 6 and `CHAT_API_KEY` from section 4):

```bash
export URL SID CHAT_API_KEY
uv run --no-project --with websockets python /tmp/ws_smoke.py
echo "exit=$?"     # 0 = every non-skipped case passed; 1 = a case failed; 2 = setup error
```

* `uv run --with websockets` fetches the `websockets` package into a throwaway environment. `--no-project` matters: without it, `uv` run from inside the repo would sync the project's own environment.
* Without `uv`: `pip install websockets` (in a throwaway venv), then `python /tmp/ws_smoke.py` (or `py` on Windows).
* `--url` and `--sid` override `$URL` and `$SID`. With no `SID`, the script uses `smoke-ws-<epoch>`.

Expected output (default run; `f` and `g` print before `e` because e runs last):

```text
Target https://…  session_id smoke-…  websockets 17.4
Got a session token from POST /auth/session (1 call); it expires in about 1800 s
[PASS] a  no credential -> 403: refused with HTTP 403
[PASS] b  token for another session_id -> 403: refused with HTTP 403
[PASS] c  token for SID -> bearer + answer: accepted with 'bearer'; one message answered (… chars, refusal=False, escalated=False)
[PASS] d  API key -> bearer + answer: accepted with 'bearer'; one message answered (… chars, refusal=False, escalated=False)
[SKIPPED] f  error text is generic: no server error happened, so there was no error text to check (forcing one is local-only: --expect-server-error)
[PASS] g1 foreign Origin + valid key -> 403: refused with HTTP 403
[PASS] g2 own Origin + token -> bearer: accepted with subprotocol 'bearer' for Origin https://…
[SKIPPED] e  token expiry -> 4401: opt-in; rerun with --expiry (waits about 1805 s)
Summary: 6 passed, 0 failed, 2 skipped
```

`d` failing with `HTTP 403` means the `CHAT_API_KEY` in your shell is not the one on the service. g1 is only meaningful when d passes (with a wrong key, g1 gets `403` for the key, not the Origin).

**Case g, the Origin check.** g2 failing with `HTTP 403` means the service does not recognise its own origin. `/ws` builds it from `X-Forwarded-Proto` (`https` on Cloud Run) and `Host`, so it does not depend on `--proxy-headers`; check that `$URL` is exactly `https://<host>` with no path or trailing slash, and that the revision runs `b4502fa` (`DIGEST`). It also means browsers on the sample page cannot chat (6.5 fails too): do not shift traffic. g1 failing (accepted) means the foreign origin got through: check that `CORS_ALLOWED_ORIGINS` is unset (step 6).

**Separate one-off command for the Origin check** (same as g1, if you only want this case; needs `CHAT_API_KEY` and `WSURL`):

```bash
uv run --no-project --with websockets python - <<'EOF'
import asyncio, os, websockets
async def main():
    try:
        async with websockets.connect(os.environ["WSURL"] + "/ws/origin-check",
                                      origin="https://origin-check.invalid",
                                      subprotocols=["bearer", os.environ["CHAT_API_KEY"]]):
            print("FAIL: accepted a foreign Origin")
    except Exception as exc:
        code = getattr(getattr(exc, "response", None), "status_code", None) or getattr(exc, "status_code", None)
        print("PASS: refused with HTTP", code if code else type(exc).__name__)
asyncio.run(main())
EOF
```

Expect `PASS: refused with HTTP 403`. (`export WSURL CHAT_API_KEY` first.)

**Case e, token expiry (opt-in, about 30 minutes).** Production cannot shorten the token lifetime: it is `auth.session_token_ttl_seconds: 1800` (30 min) in `config/config.yaml`, which `src/config.py` `load_config()` reads; it is baked into the image and no env var overrides it. The script reads the real expiry from the `/auth/session` response, prints the wait up front, and waits until 5 s past it: about **1805 s**. Run it once, for example in a second terminal while you do 6.5–6.7:

```bash
uv run --no-project --with websockets python /tmp/ws_smoke.py --expiry
```

This runs a–d and f first, then e. To keep production at two questions, run this **instead of** the default run, not after it. Run separately, it makes a second `/auth/session` call and asks c and d's questions again.

Caveat **[inferred: Cloud Run behaviour]**: Cloud Run ends a WebSocket when the service's request timeout is reached (default 300 s). The deploy in step 5 does not set `--timeout`, so the service keeps its current value. Check it (read-only):

```bash
gcloud run services describe $SERVICE --region $REGION --format="value(spec.template.spec.timeoutSeconds)"
```

If it is below about 1806, the platform drops the held socket before the token expires. e1 then prints `SKIPPED` with `inconclusive: the server or platform closed the socket after … s with code …`, and the `4401` path is covered only by the local test below. e2 (the expired token is refused at the handshake with `403`) still runs and must pass. Do not raise the timeout just for this test: that is a production change outside PER-12.

**Case f, error text.** Production cannot be made to fail safely: forcing a server error means breaking its DB or LLM settings, which is a production change and shows errors to real users. So on production f is **passive**: if c or d got a server error, f checks that the reply is exactly `Sorry, something went wrong. Please try again.` (`WS_ERROR_ANSWER` in `src/api/app.py`) with no internal text (`Traceback`, `psycopg`, `postgresql://`, …), and c/d themselves fail, because the service is up but cannot answer (check the logs; see the rollback decision checklist). If no error happened, f is `SKIPPED`. The forced-error proof is **local-only**: `--expect-server-error` makes c and d expect the generic reply. **Never use that flag against production**; c and d would fail there.

**Tested locally on 2026-11-27 against `master` at `b4502fa`** (same method as the history below): the real app from `b4502fa` started with `uvicorn` (default logging and `--proxy-headers`, as in the Dockerfile `CMD`), dummy secrets, `TRUSTED_PROXY_HOPS=1`, `CORS_ALLOWED_ORIGINS` unset, and the lifespan (DB pool, checkpointer, LLM, embedder, vector store, Slack) and graph stubbed; no outbound calls. Plain `http://127.0.0.1`, so no TLS and no Cloud Run front end. Not run against Cloud Run.

| Local run on `b4502fa` | Result |
|---|---|
| The script as it was for `7fd108d` (a–f), unchanged, `websockets` 17.4 | a, b, c, d `PASS`; e, f `SKIPPED`; exit 0. The API auth checks still hold on the new master. |
| The script above (with case g), `websockets` 17.4, 15.0.1 and 13.1 | a, b, c, d, g1, g2 `PASS`; e, f `SKIPPED`; "6 passed, 0 failed, 2 skipped"; exit 0 on all three versions |
| `GET /` and `GET /widget/rag-widget.js` | both `200` (the sample page and the widget bundle are served) |
| 6.8 rate limit: 11 × `POST /auth/session` with `X-Forwarded-For: <network A>` | 10 × `200`, then `429` |
| 6.8: then one request with `X-Forwarded-For: <network B>` | `200` (separate bucket) |
| 6.8: then `X-Forwarded-For: <spoofed>, <network A>` | `429` (the client-sent left entry is ignored) |
| 6.8: `Rate-limit key source` line in the server output | **not emitted** with uvicorn's default logging (logged at `INFO`); fixed by the logging fix, see below |

No output contained the key or a token.

**Re-tested locally on 2026-11-27 with the logging fix** (the line is now logged at `WARNING`; same method: `uvicorn src.api.app:app --proxy-headers` with no logging flags, dummy secrets, `TRUSTED_PROXY_HOPS=1`, lifespan stubbed). Two `POST /auth/session` requests with `X-Forwarded-For: 198.51.100.7` and then `198.51.100.8` (both `200`) printed exactly one line on stderr:

```text
Rate-limit key source: peer=198.51.100.7 X-Forwarded-For='198.51.100.7' TRUSTED_PROXY_HOPS=1 -> key=198.51.100.7
```

Locally `peer` is the forwarded address because uvicorn's `--proxy-headers` trusts `127.0.0.1`; on Cloud Run it is Google's front end. No token or key appeared in the output.

**History: tested locally on 2026-11-26 against `master` at `7fd108d`** (the original target; API auth only, before the widget, CORS and rate-limit work). The app was started with `uvicorn` with dummy secrets, the DB pool, checkpointer, LLM, embedder, vector store and Slack stubbed, and outbound network blocked (no outbound attempt was made). Tested with `websockets` 17.4 (via `uv`) and 15.0.1. Not run against Cloud Run. The script then had cases a–f only.

| Local run on `7fd108d` (history) | Result |
|---|---|
| Default | a, b, c, d `PASS`; e, f `SKIPPED`; exit 0 |
| `--expiry`, TTL set to 20 s in the local config | a–d `PASS`; e1 close `4401` `PASS`; e2 `HTTP 403` `PASS`; f `SKIPPED`; exit 0 |
| Forced graph error (exception text containing a DB URL and password), `--expect-server-error` | a–d `PASS` (c, d got the generic reply); f `PASS` (2 of 2 replies exactly the generic text); exit 0 |
| Wrong `CHAT_API_KEY` | d `FAIL` (`HTTP 403`); exit 1 |
| Proxy that cuts sockets after 8 s, `--expiry` | e1 `SKIPPED` (inconclusive, code 1006); e2 `PASS`; exit 0 |
| Server that leaks the exception text | f `FAIL`; exit 1 |
| `/auth/session` limit used up; `CHAT_API_KEY` unset; URL unreachable | `SETUP ERROR` with a clear message; exit 2 |

No output contained the key, a token, the session secret, the fake DB password or a traceback.

Delete the script when verification and aftercare are done: `rm -f /tmp/ws_smoke.py`.

**Optional alternative: websocat** **[inferred: tool and flags; not tested: websocat was not installed]**. Needs `TOKEN` from 6.3:

```bash
# No credential → handshake fails with 403
websocat -v "$WSURL/ws/$SID" < /dev/null
#   expect an error mentioning 403 / "Forbidden"; no connection

# Token for a different session_id → 403
websocat -v --protocol "bearer, $TOKEN" "$WSURL/ws/some-other-session" < /dev/null

# Valid token for $SID → connects, answers
echo '{"query":"How do I reset my password?","corpus_id":"customer_support"}' \
| websocat -v --protocol "bearer, $TOKEN" "$WSURL/ws/$SID"
#   expect one JSON line: {"answer": "...", "citations": [...], "refusal": false, ...}
```

### 6.5 The embedded widget answers in a browser, on desktop and at phone size (AC-15, PER-20 AC-17)

This replaces the old full-page chat check: `/` is now the sample "Meridian Labs" page, with the widget as a launcher in the corner. Use a **private window** for each run, so no old `widget.js` is cached and no saved panel state (`sessionStorage`) is restored. Every open/reconnect calls `POST /auth/session` (10/min per IP), so do not toggle the panel more than a few times a minute.

**A. Desktop** (a normal-size window):

1. Open DevTools → Network (tick "Preserve log"), then open `$URL/`.
2. **Closed widget makes no requests.** The page shows the Meridian Labs site with a round **launcher button bottom-right** (20 px from the edges). In Network, only static files have loaded: `/`, `/static/sample.css`, `/widget/rag-widget.js`, `/widget/rag-widget.css`, `/widget/vendor/marked.esm.js`, `/widget/vendor/purify.es.js`. There is **no** `/auth/session` request and **no** `/ws` request. Wait 10 s; still none. The Console shows no errors (a `rag-widget:` warning would mean a bad `data-*` setting).
3. **Open it.** Click the launcher. The panel opens in its **compact** size above the launcher, the input has focus, and Network now shows one `POST /auth/session` → `200`, then `/ws/<uuid>` → `101` with request header `Sec-WebSocket-Protocol: bearer, <token>` and **no token in the URL**. The header status reads `Connected`.
4. **Ask a real question** with the "Customer Support" corpus, for example `How do I reset my password?`. Expect an answer rendered as text (not raw Markdown) **with citations** (citation chips under the answer). A refusal, the generic "Sorry, something went wrong", or a status of `Can't reach support — retrying…` is a failure.
5. **Panel states.**
   * Click enlarge: the panel becomes **large**; the button's label changes to "Shrink". Click it: back to **compact**.
   * Enlarge again, then press `Esc` twice: large → compact → **closed** (launcher only).
   * Reopen, then click minimise (the `—` button): **closed**. In Network, the `/ws` connection ends (PER-21: the socket closes when the panel is minimised). Reopen: a new `/auth/session` + `/ws` `101`, and the earlier conversation is still there.
   * With the panel open, switch to another browser tab for a few seconds and come back: the socket closes while the tab is hidden and reconnects when it is shown.
   * Reload the page with the panel open: it comes back open with the conversation (same tab, `sessionStorage`).
6. Minimise, then open a new private window on `$URL/` and leave the widget closed for 10 s: again no `/auth/session` and no `/ws` (a closed widget makes no requests).

**B. Phone size, 375 × 667** (PER-20 AC-17):

1. In a new private window, DevTools → device toolbar → "Responsive", set **375 × 667**, then open `$URL/` (reload after resizing).
2. The launcher is visible bottom-right and does not cover the page text badly; nothing overflows horizontally.
3. Tap the launcher: the open panel **fills the screen** (below 640 px wide, by design), and the launcher and the enlarge button are hidden. The minimise button and the input are usable.
4. Ask a real question; expect an answer **with citations**, readable without horizontal scrolling.
5. Minimise: back to the page with the launcher.

Optional: repeat B on a real phone (that also gives you the "second network" for 6.8 if it is on mobile data).

Record in your deploy notes: desktop answered with citations (yes/no), 375 × 667 answered with citations (yes/no), closed widget made no requests (yes/no). These close PER-20 AC-17 (8.3).

### 6.6 The service has all 10 env vars (AC-15, updated)

Already done in step 6 (section 5). Re-run it after the traffic shift if you used option A. The count must be **10** (7 existing + `CHAT_API_KEY`, `SESSION_TOKEN_SECRET`, `TRUSTED_PROXY_HOPS`; no `CORS_ALLOWED_ORIGINS`). PER-12's ticket says 9 because it predates PER-22.

### 6.7 `rag-demo-keepalive` still gets 200 (AC-15, spec step 8)

Run this **after** traffic is on the new revision. The job calls the main URL, not the tag URL.

```bash
gcloud scheduler jobs run rag-demo-keepalive --location $REGION
# wait ~30 s, then:
gcloud logging read \
  'resource.type="cloud_run_revision" AND resource.labels.service_name="rag-demo" AND httpRequest.requestUrl:"/health"' \
  --freshness=10m --limit 5 \
  --format="value(timestamp,resource.labels.revision_name,httpRequest.status)"
```

Expect `200` lines whose revision is `$NEW_REVISION`. The spec's query has no service or time filter, so it could show old `200`s from before the deploy. The filter above avoids that. **[inferred]**

Also check the job's own status:

```bash
gcloud scheduler jobs describe rag-demo-keepalive --location $REGION \
  --format="value(schedule,lastAttemptTime,status)"
```

`status` empty or code `0` means the last attempt succeeded. **[inferred]**

### 6.8 Rate limits count each visitor separately (PER-22)

Run this **after** traffic is on the new revision (main URL). Before B, close every widget tab and wait **at least 60 s** after your last `POST /auth/session` (6.3, 6.4 and 6.5 all make some), because those count against the same 10-per-minute bucket.

**A. Record the rate-limit key source (PER-22 "Done when": what `request.client.host` and `X-Forwarded-For` contain on the deployed service).**

Each app process logs one line, at `WARNING`, on its first rate-limited request (`POST /auth/session` or `POST /chat`). Read it, filtered to this service and the last 15 minutes:

```bash
gcloud logging read \
  'resource.type="cloud_run_revision" AND resource.labels.service_name="rag-demo" AND textPayload:"Rate-limit key source"' \
  --freshness=15m --limit 5 \
  --format="value(timestamp,resource.labels.revision_name,textPayload)"
```

The line goes to stderr as plain text, so filter on its text as above, not on severity: Cloud Run may not record a severity for plain-text lines **[inferred: not checked on Cloud Run]**. Each instance logs the line once, on its first keyed request; a revision that has only served `/health` has not logged it yet. The line needs a build that includes the logging fix (merged after `b4502fa`): on `b4502fa` itself it was logged at `INFO` and dropped, so make sure `DEPLOY_COMMIT` includes the fix.

The line looks like this (checked locally on stderr, see the 6.4 results):

```text
Rate-limit key source: peer=<peer address> X-Forwarded-For='<your public IP>' TRUSTED_PROXY_HOPS=1 -> key=<your public IP>
```

Record `peer`, `X-Forwarded-For` and `key` in your deploy notes (they are IP addresses, not secrets, but keep them out of public places). Pass when:

* `key` equals **your own public IP** (the network you ran 6.3/6.4 from; your router shows it, or `curl -s https://checkip.amazonaws.com` **[inferred: third-party service]**);
* `key` is **not** a Google address and not the same as `peer` (the peer is Google's front end). If `X-Forwarded-For` holds two entries and the last one is a Google address, the right value is `TRUSTED_PROXY_HOPS=2`: fix it with `--update-env-vars TRUSTED_PROXY_HOPS=2` (a new revision; not a rollback) and repeat. **[inferred: Cloud Run currently appends one entry]**

**B. The 11th token request from one network gets `429`; a second network still succeeds (PER-22 "How to check").**

Check 3.5 first: with more than one instance, a missing `429` is inconclusive. Then, from your machine, within a few seconds:

```bash
for i in $(seq 1 11); do
  curl -s -o /dev/null -w "%{http_code} " -X POST "$URL/auth/session" \
    -H "Content-Type: application/json" -d "{\"session_id\":\"rl-check-$i\"}"
done; echo
# expect: 200 200 200 200 200 200 200 200 200 200 429
```

Then, **within the same minute**, from a **second network**:

* Cloud Shell: set `URL` there and run the same `curl` once (`… -d '{"session_id":"rl-check-b"}'`) → expect `200`; or
* a phone on mobile data (Wi-Fi off): open `$URL/` and open the widget → it connects (`Connected`) and can answer, which needs a `200` from `/auth/session`.

| Result | Meaning |
|---|---|
| 10 × `200`, then `429`; second network `200` | **Pass.** Each visitor has its own bucket. |
| `429` before the 11th | Earlier requests from your network were still in the window. Wait 60 s and repeat. |
| No `429` at all | More than one instance (3.5), or more than a minute elapsed. Repeat quickly; if it persists, record as inconclusive. |
| Second network also `429` | All visitors share one bucket: `TRUSTED_PROXY_HOPS` is not in effect. Check its value (step 6) and A. Not a rollback reason (the old code shared one bucket too), but PER-22 is not done. |

This costs 11 token mints and no LLM calls. Your network cannot get a widget token for up to a minute afterwards. Record the code sequence and the second-network result in your deploy notes.

### 6.9 Clean up the shell

```bash
unset TOKEN
# Keep CHAT_API_KEY / SESSION_TOKEN_SECRET until aftercare is done, then:
# unset CHAT_API_KEY SESSION_TOKEN_SECRET
```

---

## 7. Rollback

### When to roll back (decision checklist)

Roll back **now** if any of these is true after traffic moved to the new revision:

- [ ] `/chat` with the correct `CHAT_API_KEY` does not return `200` (6.2).
- [ ] `/` does not show the launcher, or the widget in a fresh private window cannot answer a question (6.5, desktop or 375 × 667), and reloading does not help.
- [ ] `/ws` refuses the service's own origin (6.4 g2 fails): browsers cannot chat.
- [ ] `/health` does not return `200`, or keep-alive calls fail (6.1, 6.7).
- [ ] Error logs on the new revision show a spike of 5xx or exceptions.
- [ ] Fewer than 10 env vars, or any of the original 7 is missing (someone used `--set-env-vars`). Roll back first, then fix.
- [ ] `/chat` or `/ws` **accepts** a request with no credential (the old code is live by mistake). Check `NEW_REVISION` and `DIGEST`; this is a wrong-image problem, not a reason to keep the deploy.

Do **not** roll back for these. They are expected, or fixable forward:

- `scripts/eval.py` or another HTTP client gets `401`. Give it the new key (section 8).
- A browser tab opened before the deploy shows "reconnecting" forever. Reload the page (it then shows the new sample page).
- `POST /auth/session` returns `429` during repeated testing. Wait a minute.
- The `Rate-limit key source` line is missing from the logs (6.8 A). Check that `DEPLOY_COMMIT` includes the logging fix and that the revision has had a keyed request; the rate limits themselves are proven by 6.8 B.
- The 6.8 B test shows a shared bucket or no `429`. Same or better than before the deploy; fix `TRUSTED_PROXY_HOPS` forward with `--update-env-vars`, or record it as inconclusive.
- A minor visual issue in the widget that does not stop it answering. Note it for a follow-up.

With option A, if checks fail on the **tag URL**, nothing has reached users. Do not shift traffic. No rollback is needed; just investigate.

### How to roll back (spec "Rollback")

```bash
gcloud run services update-traffic $SERVICE --region $REGION --to-revisions=$PREV_REVISION=100
```

If this shell is gone, set `SERVICE`, `REGION` and `PREV_REVISION` again from your deploy notes.

This still applies unchanged on `b4502fa`: the rollback only moves traffic, and `PREV_REVISION` is the pre-auth build recorded in 3.1.

**What users see after a rollback.** Rolling back removes **everything** in the overview table, not only the auth change: the launcher, the sample page and `/widget/*` disappear, and **the old full-page chat returns at `/`** (old `static/index.html` + `static/widget.js`, no token). `/chat` and `/ws` are open again without a credential, the `/ws` `Origin` check is gone, and the rate limits are back to one shared bucket. Browser tabs that had the new widget open lose their socket; after a reload they get the old full-page chat. The `rag_widget.*` `sessionStorage` keys left in those tabs are harmless (the old page does not read them).

### What to do about the new env vars and secrets

* **Leave them.** The spec says the old code ignores `CHAT_API_KEY` and `SESSION_TOKEN_SECRET`; it also ignores `TRUSTED_PROXY_HOPS` (it has no code that reads it). They live on the new revision; the old revision keeps its own 7 vars.
* Do **not** run `gcloud run services update --remove-env-vars …` as part of a rollback. It creates yet another revision from the **new** image without its secrets, which would fail to start. **[inferred]**
* Keep the values in the password manager, so the next attempt can reuse them. If they were exposed during the incident, generate new ones for the next attempt.

### Verify the rollback worked

```bash
gcloud run services describe $SERVICE --region $REGION --format="yaml(status.traffic)"
#   expect percent: 100 on $PREV_REVISION

curl -s "$URL/health"     # use the main service URL; expect status ok
# Old behaviour is back: /chat without a credential answers again (this runs the LLM once).
curl -s -o /dev/null -w "%{http_code}\n" -X POST "$URL/chat" \
  -H "Content-Type: application/json" -d '{"query":"hi"}'      # 200 on the old code
curl -s -o /dev/null -w "%{http_code}\n" "$URL/widget/rag-widget.js"   # 404: the new widget is gone
```

Then open `$URL` in a fresh private window: expect the **old full-page chat** (no launcher), and ask a question.

### After a rollback: traffic is now pinned **[differs from ticket]**

`--to-revisions=$PREV_REVISION=100` pins traffic to that revision by name. The spec says "the next `gcloud run deploy` moves traffic to the latest revision again". In standard Cloud Run behaviour, once traffic is pinned, a new deploy gets **0%** traffic until you run **[inferred]**:

```bash
gcloud run services update-traffic $SERVICE --region $REGION --to-latest
```

Check `status.traffic` after any later deploy.

---

## 8. Aftercare

### 8.1 Update clients of `/chat`

* **`scripts/eval.py`** (PER-8): it exits before sending anything if no key is set.

  ```bash
  CHAT_API_KEY=<prod key from the password manager> python scripts/eval.py --base-url $URL
  # or: python scripts/eval.py --api-key <prod key> --base-url $URL   (the key then appears in shell history; prefer the env var)
  ```

  Better still, export it in the current shell from the password manager (paste into `read -rs CHAT_API_KEY; export CHAT_API_KEY`) so it never appears in history. **[inferred]**
* **Developers' local `.env`**: add `CHAT_API_KEY` and `SESSION_TOKEN_SECRET` (see `.env.example`). Local values can be anything; the secret must be at least 32 bytes. Both `uvicorn` **and `scripts/ingest.py`** fail to start without them, because both call `load_config()`. **[differs from ticket: spec step 9 does not mention ingest.py]**
* **Any other HTTP or WebSocket client** of the prod service (scripts, monitors, integrations, other services): none are named in the ticket or repo. Find them (Cloud Run request logs from before the deploy, team knowledge) and give each `Authorization: Bearer <key>`, or for `/ws`, subprotocols `["bearer", <key>]`. Prefer a session token for anything running in a browser. **[inferred]**
* Unauthenticated `401`s in the logs after the deploy point to clients you missed.

### 8.2 Rotate a secret if it was exposed (spec "Rotating a secret")

```bash
NEW_KEY=$(openssl rand -hex 32)
gcloud run services update $SERVICE --region $REGION --update-env-vars CHAT_API_KEY=$NEW_KEY
# or, for the HMAC key:
# NEW_SECRET=$(openssl rand -hex 32)
# gcloud run services update $SERVICE --region $REGION --update-env-vars SESSION_TOKEN_SECRET=$NEW_SECRET
```

Again `--update-env-vars`, never `--set-env-vars`. This makes a new revision with the same image. Effects:

* Rotating `CHAT_API_KEY` breaks eval runs until operators get the new key. Update the password manager.
* Rotating `SESSION_TOKEN_SECRET` signs every widget out once; the widget reconnects by itself (4401 → new token).

### 8.3 Closing the tickets (after the deploy)

Nothing closes these tickets automatically. **You move each ticket to Done by hand** in Linear, once its checks below passed on the **main URL** (not only the tag URL). Add a comment to each with: deploy time (Paris time), `DEPLOY_COMMIT`, `DIGEST`, `NEW_REVISION`, `PREV_REVISION` and the results listed. **No secret values, no tokens.**

| Ticket | Closes when these passed | Put in the comment |
|---|---|---|
| **PER-12** (roll the API auth change out) | 6.1 `/health`; 6.2 `/chat` no credential → `401`, `CHAT_API_KEY` → `200`; 6.3 session token; 6.4 `ws_smoke.py` exit 0 (a–d, g PASS); 6.5 the widget at `/` answers; 6.6 **10** env vars (the ticket says 9; it predates `TRUSTED_PROXY_HOPS`); 6.7 keep-alive `200` | "AC-15 verified", the env var count (10) and why it is not 9 |
| **PER-20** (docs + widget works on Cloud Run): **AC-17** | 6.5 A desktop and 6.5 B **375 × 667**: launcher bottom-right, a real question answered with citations in each; closed widget made no requests | "AC-17 verified on desktop and 375 × 667". The ticket's docs items were done in its PR; AC-17 was the last item. |
| **PER-22** (per-visitor rate limits) | 6.8 A: the `Rate-limit key source` line recorded (peer, `X-Forwarded-For`, key = your public IP, not a Google address); **and** 6.8 B: 10 × `200`, 11th `429`, second network `200` | The log line's three values and the B result |

**PER-22:** needs a deploy that includes the logging fix (merged after `b4502fa`); on `b4502fa` itself 6.8 A cannot pass (the line was logged at `INFO` and dropped). If 6.8 A cannot be recorded, record B in a comment and **leave PER-22 open** until A is recorded.

Then:

1. Remove the `per12` tag if you used option A.
2. Leave the out-of-scope TODOs as they are (Secret Manager, dedicated runtime service account, keep-alive YAML says 72 h vs live `*/10`). File follow-up tickets if they do not exist yet.

---

## 9. Values to record in your deploy notes (not secret)

| Name | Value |
|---|---|
| Deployer / date / start time (Paris) | `<…>` |
| `DEPLOY_COMMIT` | `<sha>` (expected `b4502fa…` or later, CI green) |
| Max instances (3.5) | `<1 / other>` |
| Env var count after deploy (step 6) | `<10>`; `TRUSTED_PROXY_HOPS` = `1`; `CORS_ALLOWED_ORIGINS` absent |
| `ws_smoke.py` (6.4) | `<n passed, 0 failed, n skipped; exit 0>` |
| Widget (6.5) | desktop answered with citations `<yes/no>`; 375 × 667 `<yes/no>`; closed widget no requests `<yes/no>` |
| Rate-limit key source (6.8 A) | `peer=<…>` `X-Forwarded-For=<…>` `key=<…>` |
| 11-request test (6.8 B) | `<codes>`; second network `<200/429>` |
| `PREV_REVISION` | `<rag-demo-xxxxx-xxx>` |
| `PREV_DIGEST` | `<sha256:…>` |
| `DIGEST` (new) | `<sha256:…>` |
| `NEW_REVISION` | `<rag-demo-xxxxx-xxx>` |
| Traffic shifted at (Paris) | `<…>` |
| Rolled back? | `<no / yes, at …, why>` |

Secret values go only into the password manager.

---

## 10. Checklist

**Prerequisites**
- [ ] `gcloud` logged in as me; project `<PROJECT_ID>`; `rag-demo` visible in `us-central1`
- [ ] I have the IAM roles in section 2 (or Owner/Editor)
- [ ] `uv` (or Python with `websockets`) available for the 6.4 script; password manager open
- [ ] Desktop browser with DevTools (device toolbar) for 6.5; a second network (phone on mobile data, or Cloud Shell) for 6.8

**Pre-flight**
- [ ] `PREV_REVISION`, `PREV_DIGEST` recorded; traffic 100% on `PREV_REVISION`
- [ ] Env var names listed: exactly the 7 expected, all plain, no `CHAT_API_KEY` / `SESSION_TOKEN_SECRET` / `TRUSTED_PROXY_HOPS` / `CORS_ALLOWED_ORIGINS` yet
- [ ] Master CI green on the commit to deploy
- [ ] Clean checkout; `git rev-parse HEAD` = that commit (`b4502fa` or later, **not** `7fd108d`); PER-8…11 and PER-14…22 in the log; `CMD` has `--proxy-headers`; old `static/index.html` and `static/widget.js` gone
- [ ] Max instances recorded (3.5); expect 1

**Secrets and settings**
- [ ] `CHAT_API_KEY` and `SESSION_TOKEN_SECRET` generated in variables, length 64 each, never printed
- [ ] Both saved in the password manager; clipboard cleared
- [ ] `TRUSTED_PROXY_HOPS=1` ready; `CORS_ALLOWED_ORIGINS` deliberately **not** set (decision box in 4.5)

**Build and deploy**
- [ ] `gcloud builds submit` succeeded; `DIGEST` taken from **that** build's ID (`builds describe $BUILD_ID`), not from `builds list --limit=1`
- [ ] `DIGEST` recorded and matches my build
- [ ] ONE `gcloud run deploy` with `--image $IMAGE@$DIGEST` and `--update-env-vars CHAT_API_KEY=…,SESSION_TOKEN_SECRET=…,TRUSTED_PROXY_HOPS=1` (**not** `--set-env-vars`), with `--no-traffic --tag per12` (option A) or without (option B)
- [ ] **10** env vars on the service (7 + 3; `count: 10`, all plain); `TRUSTED_PROXY_HOPS` = `1`; no `CORS_ALLOWED_ORIGINS`; new revision's digest = `DIGEST`

**Verify (6.1–6.6 on tag URL, then everything on main URL after `--to-latest`)**
- [ ] `/health` → `{"status":"ok","db":"ok"}`, no `detail`
- [ ] `/chat` no credential → 401 (+ `WWW-Authenticate: Bearer`); wrong key → 401; `CHAT_API_KEY` → 200
- [ ] `/auth/session` → token; `/chat` with token + matching `session_id` → 200; other / empty `session_id` → 401
- [ ] 6.4 script saved to `/tmp/ws_smoke.py` (outside the repo) and exits 0: a no credential → 403; b token for another session → 403; c token → `bearer` + answer; d `CHAT_API_KEY` → `bearer` + answer; f `SKIPPED` (or `PASS`); **g1 foreign Origin → 403; g2 own Origin → `bearer`**; no `FAIL`
- [ ] (optional, once, ~30 min, instead of the default run) 6.4 with `--expiry`: e1 → `4401` `PASS`, or `SKIPPED` (inconclusive) if the Cloud Run request timeout is below ~1806 s; e2 expired token → 403 `PASS`
- [ ] 6.5 A desktop: launcher bottom-right; closed widget makes no `/auth/session` or `/ws` requests; opening it → token `200`, `/ws` `101` with `bearer` subprotocol, no token in URL; a real question answered **with citations**
- [ ] 6.5 A panel states: enlarge/shrink, `Esc` steps down, minimise closes the socket, hidden tab closes it, reopen/reload restores the conversation
- [ ] 6.5 B **375 × 667**: launcher visible; open panel fills the screen; a real question answered with citations
- [ ] (option A) `update-traffic --to-latest` done; checks repeated on main URL
- [ ] `rag-demo-keepalive` run → `/health` 200 on `NEW_REVISION`
- [ ] 6.8 A: `Rate-limit key source` query run; peer / `X-Forwarded-For` / key recorded, key = my public IP (needs a `DEPLOY_COMMIT` that includes the logging fix)
- [ ] 6.8 B (after a 60 s pause, widget tabs closed): 10 × `200` then `429`; second network → `200`

**Rollback (only if the decision checklist says so)**
- [ ] `update-traffic --to-revisions=$PREV_REVISION=100`; traffic verified; `/health` OK; `/widget/rag-widget.js` → 404; old full-page chat at `/` answers
- [ ] New env vars left in place; note that the next deploy needs `--to-latest`

**Aftercare**
- [ ] eval run with the new key succeeds (`CHAT_API_KEY=… python scripts/eval.py --base-url $URL`)
- [ ] Developers' `.env` updated (server and `ingest.py`)
- [ ] Other HTTP/WS clients found and updated; no unexpected 401s in logs
- [ ] `per12` tag removed; shell variables unset; `/tmp/ws_smoke.py` deleted
- [ ] Closing the tickets (8.3), each moved to Done **by hand**: PER-12 (comment with commit, digest, revisions, 10 env vars; no secrets); PER-20 (AC-17 on desktop and 375 × 667); PER-22 only once 6.8 A **and** B are recorded

---

## 11. Where the tickets and specs are out of date with the merged code

Items 1–9 were found for `7fd108d` and still hold on `b4502fa` unless noted. Items 10–16 are new for `b4502fa`.

1. **No `/ws` check in the rollout.** PER-11 (merged after PER-12 was written) makes `WS /ws/{session_id}` refuse handshakes without the `["bearer", <credential>]` subprotocols (403) and close expired tokens with 4401. The ticket's "Done when", AC-15 and spec step 7 never test `/ws`. Added as 6.4 and in the browser check 6.5.
2. **Session token minted but never used.** Spec step 7 calls `POST /auth/session` but does not use the token on `/chat`. The code accepts a token only when `body.session_id` equals the token's `sid`, and rejects an empty `session_id`. Added as 6.3.
3. **"The next `gcloud run deploy` moves traffic to the latest revision again"** (spec Rollback). After `--to-revisions=$PREV_REVISION=100`, traffic is pinned; a new deploy normally gets 0% until `update-traffic --to-latest`. **[inferred from Cloud Run behaviour, not from the repo]**
4. **Spec step 9 omits `scripts/ingest.py`.** It also calls `load_config()`, so it now needs `CHAT_API_KEY` and `SESSION_TOKEN_SECRET` too (`.env.example` says so).
5. **Spec step 8's log query** has no service or time filter, so it can show `200`s from before the deploy. Section 6.7 filters by service and the last 10 minutes and shows the revision.
6. **Spec step 4 builds from the local directory** without saying it must be a clean checkout of the CI-green commit. Added 3.4.
7. **"9 env vars" vs "seven required variables".** `ARCHITECTURE.md` (§5) counts the seven variables `load_config()` requires, which differ from the "7 existing" on the service (`ARK_API_KEY` and `SLACK_WEBHOOK_URL` are optional to `load_config()`). Not a contradiction, but easy to confuse. Clarified in step 6. **On `b4502fa` the target is 10, not 9** (item 10).
8. **Keep-alive schedule** (known, out of scope): `deploy/cloud-scheduler-keepalive.yaml` and `ARCHITECTURE.md` say every 72 h; the live job runs every 10 minutes.
9. Minor, not a conflict: the secret-length hint in `src/config.py`'s error message uses `token_urlsafe(32)` (43 chars); the ticket uses `token_urlsafe(48)` (64 chars). Both meet the 32-byte minimum.
10. **PER-12 "The service lists 9 env vars" → 10.** PER-22 (merged after PER-12 was written) needs `TRUSTED_PROXY_HOPS=1` on Cloud Run, so this deploy adds three vars, not two. `CORS_ALLOWED_ORIGINS` stays unset (same-origin), so it does not add an 11th. Step 6, 6.6 and the checklist use 10.
11. **PER-12 "The widget at the service URL answers a question"** and spec step 7 describe the old full-page chat. On `b4502fa`, `/` is a sample host page and the widget is a launcher that must be opened first; `static/index.html` and `static/widget.js` are gone. 6.5 checks the launcher, on desktop and at 375 × 667 (PER-20 AC-17).
12. **The spec's rollback says nothing about the widget.** On `b4502fa`, rolling back to the pre-auth revision also removes the embedded widget and restores the old full-page chat (section 7).
13. **`Rate-limit key source` log line not emitted on `b4502fa` (PER-22, `.env.example`, `ARCHITECTURE.md` §4). Fixed after `b4502fa`.** `.env.example` says to check this line after deploying, `ARCHITECTURE.md` says the first keyed request logs it, and PER-22's "Done when" needs it. On `b4502fa` it was logged at `INFO`, and with the Dockerfile `CMD` (uvicorn's default logging) nothing configures the root logger, so the line was dropped (6.4 results). The logging fix logs this one line at `WARNING`, which reaches stderr through Python's last-resort handler without any logging configuration; message and fields are unchanged, so the 6.8 A query matches it. Verified locally on stderr (6.4 results). Deploy a commit that includes the fix for 6.8 A to pass.
14. **PER-20's note "if `/ws` refuses same-origin browsers, check that `--proxy-headers` is in the deployed image".** `--proxy-headers` is in the image, but it is not what makes the same-origin check work on Cloud Run: `/ws` builds its own origin from `X-Forwarded-Proto` and `Host` directly (`_ws_origin_allowed`; the Dockerfile comment says so too), and uvicorn ignores forwarded headers from Google's front end anyway (`--forwarded-allow-ips` defaults to `127.0.0.1`). If g2 fails, check `$URL` and the image digest (6.4, case g).
15. **`--proxy-headers` does not give the client IP on Cloud Run** (PER-22 notes). That is why the rate-limit key uses `TRUSTED_PROXY_HOPS` instead. Do not "fix" it with `--forwarded-allow-ips '*'`: uvicorn would then take the leftmost, client-controlled `X-Forwarded-For` entry.
16. **PER-22 assumes `--max-instances 1`.** Nothing in the repo (`cloudbuild.yaml`, `deploy/`, the docs) records it and this deploy does not set it, and the in-memory limits are per instance. 3.5 checks it (read-only); a higher value makes the 6.8 B result inconclusive, not failed.

---

## 12. Routine deploys: `scripts/deploy.ps1` (PER-44)

Use this to ship the latest `origin/master` when the env vars stay as they are. It is written for Windows PowerShell 5.1 and also runs on PowerShell 7. Added 2026-11-29, after a deploy reported success but shipped the previous image.

### 12.1 What it does, and where it stops

The script runs these steps in order and **stops at the first one that fails**. It checks the exit code of every command.

1. **gcloud and git are on the PATH.** If not, it stops before running anything else.
2. **The checkout is clean and is the latest `origin/master`.** It runs `git fetch origin master`. It then refuses any changed or untracked file (`git status --porcelain --untracked-files=all` must print nothing), and any `HEAD` other than `origin/master`: a feature branch, an unpushed commit or a stale checkout.
3. **Account, project and service.** It reads the active account, the project (`-Project`, else `gcloud config get-value project`), the service's current revision and its URL. These are read-only commands, always with `--format`, so no env var value is printed.
4. **Build.** `gcloud builds submit --config cloudbuild.yaml --substitutions=_BUILD_COMMIT=<HEAD> --async` returns the ID of **this** build. The script polls `gcloud builds describe <ID>`. When the build ends, it deletes **this** build's source upload from the `<project>_cloudbuild` bucket (that bucket is in the US multi-region, which is not free-tier storage), then stops unless the status is `SUCCESS`.
5. **Digest from that build.** It reads `gcloud builds describe <ID>`. The build's `_BUILD_COMMIT` must equal `HEAD`, and the digest is the one the build lists for `…/rag-demo/app:latest`. It never uses `gcloud builds list --limit=1` or the moving `:latest` tag.
6. **Deploy.** `gcloud run deploy rag-demo --region us-central1 --image <image>@<digest> --quiet`. Only `--image` is passed, so the service keeps all its env vars. No secret is passed on the command line or printed.
7. **Checks after the deploy.** A **new** Ready revision must serve **100%** of traffic and run that digest. `GET <service URL>/health` must report the commit that was built; the script retries for up to 3 minutes. If a check fails, the script prints the rollback command. Nothing is deleted in that case, so that command still works.
8. **Free-tier cleanup (PER-58).** Only after every check in step 7 passed, it deletes every other image in `…/rag-demo/app`, so the registry holds just the live image (the 0.5 GB free tier fits one ~336 MB image). It refuses to delete anything if the live digest is not in the list. It sends each delete with `gcloud artifacts versions delete --async` and never waits for it; waiting (and `gcloud artifacts docker images delete`) reported `PERMISSION_DENIED` on the operation even for a project Owner (2026-11-30), while the deletes still went through slowly in the background. The registry's listings lag behind deletes for a while, so a version that is listed but answers "not found" counts as deleted. A failed cleanup prints `WARNING` but the deploy still counts as done.

`-DryRun` runs steps 1–3 and prints the commands of steps 4–8 without running them. Nothing is built, deployed or deleted.

### 12.2 How to run it

**Never run it from `D:\GitHub\rag-demo`.** That folder may have unpushed commits or local files. `gcloud builds submit` uploads the local folder, not GitHub's `master` (the script would refuse that folder anyway if it is not clean and at `origin/master`). Use a fresh clone, or a worktree made with `git worktree add --detach <dir> origin/master` from a clean clone:

```powershell
# Open a NEW PowerShell window, so the PATH is current. gcloud must answer:
gcloud --version
gcloud auth list --filter=status:ACTIVE --format="value(account)"   # your own account

# A fresh clone at origin/master, outside D:\GitHub\rag-demo
$dir = Join-Path $env:TEMP ("rag-demo-deploy-" + (Get-Date -Format yyyyMMdd-HHmmss))
git clone --quiet https://github.com/EnZa666/rag-demo.git $dir
cd $dir
git log --oneline -1          # the commit that will ship

# 1. Checks only
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\deploy.ps1 -DryRun
# 2. The real deploy
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\deploy.ps1
```

Add `-Project <PROJECT_ID>` if `gcloud config get-value project` is not the rag-demo project. The script sets the project for its own process only.

If gcloud is installed but not found, add its folder to the PATH of this window. The folder depends on where the SDK was installed (it may be on another drive; `where.exe gcloud` in a window where gcloud works shows it). For example:

```powershell
$env:Path = "$env:LOCALAPPDATA\Google\Cloud SDK\google-cloud-sdk\bin;$env:Path"
```

### 12.3 What success looks like

The script ends with `==> Deployed`. It prints the commit, the build ID, the digest, `<old revision> -> <new revision> (100% of traffic)`, what `/health` reports (`commit`, `retrieval.top_k`) and how to roll back. Write these in the ticket.

**Rollback after a routine deploy.** Step 8 deletes the previous image, so `update-traffic --to-revisions=<old>=100` no longer works once the script has finished: the old revision has no image to start from. Roll back by reverting the change on `master` and running the script again. If the script stopped at step 7, nothing was deleted and the printed `update-traffic` command still works. Any other ending is a stop: read the `STOPPED:` line.

You can check `/health` yourself:

```powershell
Invoke-RestMethod https://<service URL>/health
# status: ok, db: ok, commit: <40-character SHA>, retrieval: @{top_k=12}
```

A local server (no `BUILD_COMMIT`) reports `"commit": "unknown"`.

`scripts/eval.py` reads the same `/health` before its first request and saves `target: {base_url, commit, top_k}` in its results file, so every score says which build it measured. If a results file's `target.commit` is not the deployed commit, it does not measure that deploy. `--resume` refuses to mix runs from different commits or `top_k` values.

### 12.4 When it stops

| Message | What it means | What to do |
|---|---|---|
| `gcloud is not on the PATH` | Nothing ran. | Fix the PATH (12.2), open a new window, run again. |
| `the working tree is not clean` | Changed or untracked files. Nothing ran in gcloud. | Use a fresh clone (12.2). Don't stash and retry in `D:\GitHub\rag-demo`. |
| `HEAD is … but the latest origin/master is …` | Wrong branch, unpushed commit or stale checkout. Nothing ran in gcloud. | Merge first, or use a fresh clone. |
| `build … ended with status FAILURE` (or `TIMEOUT`, …) | The build failed. Nothing was deployed. | Read the build log URL the script printed. |
| `build … was made with _BUILD_COMMIT=…` or `lists no digest` | The build is not the expected one. Nothing was deployed. | Find out why before retrying. |
| `… run deploy … failed` | Cloud Run refused the revision, for example because it did not start. Traffic stays on the old revision. | Read the service's logs (`gcloud logging read`, see Step 5 above). |
| `no new Ready revision` or `serves N% of traffic, not 100%` | The deploy ran, but users are not on the new code. Traffic may be pinned after a rollback. | Check, then `gcloud run services update-traffic rag-demo --region us-central1 --to-latest`, or roll back with the printed command. |
| `/health reports commit '…', expected …` | The service answers with another build, or `/health` does not answer. | Check the revision and its image digest. Roll back with the printed command if needed. |

### 12.5 How it is tested

`tests/test_deploy_script.py` runs the real script with PowerShell against a throwaway git origin and a **fake** `gcloud` that logs every call. Nothing reaches Google Cloud. The tests cover:

* gcloud missing from the PATH: the script stops before any other command, also with `-DryRun`;
* a changed file, an untracked file, an unpushed commit, a stale clone and a feature branch: each is refused before any gcloud call;
* `-DryRun`: every check passes, and nothing is built or deployed;
* `builds submit` failing, a build ending `FAILURE`, `TIMEOUT` or `CANCELLED`, and a build made for another commit: no `run deploy`;
* `run deploy` failing, no new revision, traffic pinned to the old revision, and `/health` reporting another commit: each one fails, and prints the rollback command once a deploy has run;
* a full run: exactly one `run deploy`, with `--image <image>@<this build's digest>` and nothing else; every `builds describe` uses this build's ID; `builds list` is never called; every `describe` has a `--format`.

The first real deploy with the script needs the owner's go-ahead.
