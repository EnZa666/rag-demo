# Authentication for the chat API

* Author: Michael Massicks
* Status: Draft
* Date: 2026-11-26

## Problem

`POST /chat` and `WS /ws/{session_id}` accept requests from anyone. Each request runs the LLM and the embedder on our paid Ark keys, so anyone with the URL can spend our quota. Anyone who knows or guesses a `session_id` can also write into that session's checkpoint thread. The only protection today is a per-IP rate limit on `POST /chat`; `/ws` has none. `GET /health` returns raw database error text to any caller.

## Goals

* Every request to `POST /chat` and `WS /ws/{session_id}` carries a valid credential, or it is rejected before the graph runs.
* Machine clients (`scripts/eval.py`) authenticate with a static API key.
* The public web widget keeps working with no key in the page. It gets a short-lived session token from the server.
* A session token works only for the `session_id` it was issued for.
* `GET /health` stays open and stops returning exception text.
* All secret comparisons are constant-time, including the existing `X-Admin-Key` check.

## Non-goals

* User accounts, login, OAuth or SSO.
* Per-user quotas or billing.
* A rate limit on WebSocket messages. This stays a known limitation in [ARCHITECTURE.md](../../ARCHITECTURE.md#current-limitations).
* Changes to `/admin/upload` other than the constant-time key comparison.
* Bot protection on token issuing (CAPTCHA and similar).
* Key rotation tooling. A key is rotated by changing the env var and redeploying.

## User journeys

### J-1: Widget user chats

* Given: a visitor opens `/` in a browser.
* When: the widget loads, requests a session token for its `session_id`, opens `/ws/{session_id}` with that token and sends a question.
* Then: the visitor gets an answer as today. Nothing changes in the UI.

### J-2: Widget token expires during a session

* Given: a widget connection whose token has expired.
* When: the visitor sends the next message.
* Then: the server closes the socket with code `4401`. The widget gets a new token, reconnects and resends the message. The visitor sees at most the normal "reconnecting" status.

### J-3: Eval harness calls `/chat`

* Given: an operator with `CHAT_API_KEY`.
* When: they run `scripts/eval.py` with the key (flag or env var).
* Then: every request sends `Authorization: Bearer <key>` and is answered as today.

### J-4: Request with no credential or a bad one

* Given: any client.
* When: it calls `POST /chat` with no `Authorization` header, a wrong key, a malformed, expired or tampered token, or a token for a different `session_id`.
* Then: it gets `401` with `WWW-Authenticate: Bearer` and `{"detail": "Not authenticated"}`. The graph is not called, nothing is checkpointed and no LLM call is made.

### J-5: WebSocket with no credential or a bad one

* Given: any client.
* When: it opens `/ws/{session_id}` with no token, a bad token, or a token for another `session_id`.
* Then: the server rejects the handshake (the client sees HTTP 403) and never accepts the socket.

### J-6: Token endpoint is flooded

* Given: one IP requesting tokens.
* When: it goes over `auth.token_requests_per_minute`.
* Then: it gets `429` until the window resets.

### J-7: Health check while the database is down

* Given: Cloud Scheduler calls `GET /health` with no credential.
* When: the database query fails.
* Then: the response is `200` with `{"status": "ok", "db": "error"}` and no `detail`. The exception is logged on the server.

## Technical design

```mermaid
sequenceDiagram
    actor User
    participant W as Widget (widget.js)
    participant API as FastAPI
    participant G as LangGraph graph
    actor Ops as eval.py

    User->>W: Open page
    W->>API: POST /auth/session {session_id}
    API->>API: Per-IP rate limit, sign token(session_id, exp)
    API-->>W: {token, expires_at}
    W->>API: WS /ws/{session_id}, subprotocols ["bearer", token]
    API->>API: Verify signature, expiry, session_id match
    alt invalid
        API-->>W: Reject handshake (403)
    else valid
        API-->>W: Accept with subprotocol "bearer"
        W->>API: {query, corpus_id, transcript}
        API->>API: Check token not expired
        alt expired
            API-->>W: Close 4401
            W->>API: POST /auth/session, reconnect, resend
        else valid
            API->>G: ainvoke(state)
            G-->>API: state
            API-->>W: {answer, citations, ...}
        end
    end
    Ops->>API: POST /chat, Authorization: Bearer CHAT_API_KEY
    API->>API: Constant-time key compare, or verify session token
    alt invalid
        API-->>Ops: 401 WWW-Authenticate: Bearer
    else valid
        API->>G: ainvoke(state)
        API-->>Ops: ChatResponse
    end
```

### Credentials

Two kinds, both sent as bearer credentials:

| Credential | Who uses it | Format | Lifetime |
|---|---|---|---|
| API key | Machine clients (`eval.py`) | Opaque string from `CHAT_API_KEY` | Until rotated |
| Session token | Widget | `base64url(payload) + "." + base64url(HMAC-SHA256(SESSION_TOKEN_SECRET, payload))`, payload `{"sid": <session_id>, "exp": <unix seconds>}` | `auth.session_token_ttl_seconds` |

Build the token with stdlib `hmac`, `hashlib`, `base64` and `json`. Do not add a JWT library. Verification checks the signature with `hmac.compare_digest`, then `exp > now`, then `sid == session_id` of the request. Any failure has the same result: reject, with no reason given to the client. Log the reason at `INFO` without the token.

### Interfaces

**New: `POST /auth/session`**

* Request: `{"session_id": "<string, 1–128 chars, [A-Za-z0-9-]>"}`. Invalid format → `422`.
* Response `200`: `{"token": "<string>", "expires_at": <unix seconds>}`.
* No credential needed. Limited per IP to `auth.token_requests_per_minute` (slowapi, read from config at request time like `_chat_rate_limit`).

**Changed: `POST /chat`**

* Requires `Authorization: Bearer <credential>`. The credential is either the API key or a session token.
* With a session token, `body.session_id` must be set and equal the token's `sid`. An empty `session_id` with a token → `401`.
* With the API key, current behavior is kept (a `session_id` is created when empty).
* Auth runs before the rate limit counts the request, so a flood of unauthenticated requests does not use up a real client's limit. The 401 path does not call the graph.

**Changed: `WS /ws/{session_id}`**

* Browsers cannot set headers on a WebSocket, so the credential goes in `Sec-WebSocket-Protocol` as two values: `bearer`, `<credential>`.
* Accepts a session token for that `session_id`, or the API key.
* On failure, close before `accept()` (Starlette returns 403 to the client).
* On success, `accept(subprotocol="bearer")`. Never echo the token.
* Before each message, check that a session token has not expired. If it has, close with code `4401` and reason `token expired`. API key connections do not expire.

**Changed: `GET /health`**

* Same as today on success. On error: `{"status": "ok", "db": "error"}` with status `200`; the exception goes to `logger.error` only.

**Changed: `POST /admin/upload`**

* Compare `X-Admin-Key` with `hmac.compare_digest`. No other change.

### Config

New env vars, both **required** in `load_config()` (startup fails if either is missing, like `ADMIN_API_KEY`):

| Variable | Purpose |
|---|---|
| `CHAT_API_KEY` | API key for machine clients |
| `SESSION_TOKEN_SECRET` | HMAC key for session tokens, at least 32 bytes |

`load_config()` raises `ValueError` if `SESSION_TOKEN_SECRET` is shorter than 32 bytes. Add both to `.env.example`, `AppConfig` (`repr=False`) and the `tests/conftest.py` fixture.

New `config/config.yaml` block, loaded into a new `AuthConfig` dataclass:

```yaml
auth:
  session_token_ttl_seconds: 1800
  token_requests_per_minute: 10
```

### Clients

* The widget script (`widget.js`, since replaced by `static/widget/rag-widget.js`): before `connect()`, `POST /auth/session` with `sessionId`, then `new WebSocket(url, ["bearer", token])`. On close code `4401`, get a new token and reconnect, then resend the pending message. On any other close, get a new token before the existing 3-second reconnect.
* `scripts/eval.py`: add `--api-key`, defaulting to env `CHAT_API_KEY`. Send `Authorization: Bearer <key>`. Exit with a clear message if no key is set.

### ARCHITECTURE.md changes

Update the route list in section 4, the env var table in section 5, the `auth` config keys, the diagrams in sections 2 and 3.1 (token step and credential on `/chat` and `/ws`), and the "Rate limiting covers HTTP only" limitation (still true for `/ws` messages).

### Testing seams

* Test at the HTTP and WebSocket boundary with `fastapi.testclient.TestClient`, reusing the `client` fixture in `tests/test_api.py` (no lifespan, state set by hand).
* Mock only `ainvoke_graph` and the vector store. Do not mock the token sign or verify functions, `hmac` or the auth dependency. Tests must send real headers and subprotocols.
* Make the clock injectable (a `now()` function the token module calls) so tests can check expiry without sleeping.
* Unit test the token sign and verify functions directly for tampering, expiry and wrong `sid`.

## Decisions

| Decision | Chosen | Instead of | Why | Cost |
|---|---|---|---|---|
| How the public widget authenticates | Anonymous short-lived signed token from `POST /auth/session` | Static API key in the page | A key in static JS is public. Tokens bind to one session and expire. | Anyone can still mint a token, so this stops unauthenticated direct use and session hijack, not a determined scripter. Abuse stays bounded by rate limits. |
| Token format | Stdlib HMAC-SHA256 token | JWT library | One claim set and one signer. No new dependency. | Not interoperable with JWT tooling. |
| WebSocket credential transport | `Sec-WebSocket-Protocol` | `?token=` query parameter | Query strings land in Cloud Run and proxy access logs. | Slightly unusual pattern, and the server must echo `bearer`. |
| Token bound to `session_id` | Yes | Token valid for any session | Stops one token from writing into other checkpoint threads. | `/chat` callers with a token must send `session_id`. |
| Machine credential | New `CHAT_API_KEY` | Reuse `ADMIN_API_KEY` | The eval key should not grant upload rights. | One more secret to manage. |
| `/health` | Open, no error detail | Require the API key | The keep-alive job needs no secret. The response no longer leaks internals. | Health still shows DB up or down to anyone. |
| Expiry on open sockets | Check before each message, close `4401` | Check only at connect | A long-lived socket cannot outlive its token. | The widget needs reconnect-and-resend logic. |
| `Origin` check on `POST /auth/session` | No, in this change. **Superseded by [floating widget spec](../floating-widget/spec.md)**, which adds an optional `CORS_ALLOWED_ORIGINS` allow-list and a WebSocket `Origin` check. | Allow-list of origins | While the widget is same-origin only, an Origin check adds config for little protection. | Any site can embed calls to the token endpoint until the widget spec ships. |
| Token TTL | 30 minutes | Shorter or longer | Reconnects are invisible to the user, and a leaked token is short-lived. | One token request per 30 minutes for each open widget. |
| How the new secrets reach Cloud Run | Plain env vars via `--update-env-vars` | Secret Manager | Matches how the 7 existing secrets are set. No new GCP service in this change. | Values are readable by anyone with `run.services.get`. Migration is a TODO. |
| Deploy image reference | Image digest | `:latest` tag | Shows exactly which build is live and makes rollback clear. | One extra command to look up the digest. |

## Risks and rollout

* **Breaking change.** All existing `/chat` and `/ws` clients fail until they send credentials. The server and the widget ship in the same image, and `eval.py` changes in the same PR.
* **Startup failure.** The new code will not start without `CHAT_API_KEY` and `SESSION_TOKEN_SECRET`. The deploy below sets them in the same command as the new image. If the new revision fails to start, Cloud Run keeps traffic on the old revision.
* **Secrets are plain env vars.** As with the 7 existing secrets, anyone with `run.services.get` on the project can read them in the service config. This is accepted for now (see TODO below).
* **Secret handling.** Never log tokens, the API key or the secret. Rotating `SESSION_TOKEN_SECRET` invalidates all open widget tokens; the widget recovers through the `4401`/reconnect path.
* **Residual abuse.** Token minting is anonymous (see Decisions). `/ws` messages are still not rate-limited.

### Current GCP setup (checked 2026-11-26)

| Item | Value |
|---|---|
| Project | `rag-demo-515614` |
| Region | `us-central1` |
| Cloud Run service | `rag-demo` (`https://rag-demo-q7btdjalrq-uc.a.run.app`) |
| Runtime service account | `933280952264-compute@developer.gserviceaccount.com` (default compute SA) |
| Image | `us-central1-docker.pkg.dev/rag-demo-515614/rag-demo/app:latest`, built by `cloudbuild.yaml` |
| Secrets | 7 plain env vars on the service (`ARK_API_KEY`, `SUPABASE_*` ×4, `SLACK_WEBHOOK_URL`, `ADMIN_API_KEY`). Secret Manager API is not enabled. |
| Keep-alive | Cloud Scheduler job `rag-demo-keepalive`, `*/10 * * * *`, `GET https://rag-demo-933280952264.us-central1.run.app/health`, no auth header |

### Deployment steps

Run these after the PR is merged. The commands use bash syntax (Git Bash or Cloud Shell).

1. **Set shell variables.**

   ```bash
   PROJECT=rag-demo-515614
   REGION=us-central1
   SERVICE=rag-demo
   IMAGE=us-central1-docker.pkg.dev/$PROJECT/rag-demo/app
   gcloud config set project $PROJECT
   ```

2. **Generate the two secrets.** Each value is 64 URL-safe characters with no commas, so it is safe in `--update-env-vars`. Save both in your password manager. `CHAT_API_KEY` is needed again for eval runs.

   ```bash
   CHAT_API_KEY=$(python -c "import secrets; print(secrets.token_urlsafe(48))")
   SESSION_TOKEN_SECRET=$(python -c "import secrets; print(secrets.token_urlsafe(48))")
   ```

   Do not echo them or paste them into chat, tickets or commit messages.

3. **Record the current revision for rollback.**

   ```bash
   PREV_REVISION=$(gcloud run services describe $SERVICE --region $REGION \
     --format="value(status.latestReadyRevisionName)")
   echo $PREV_REVISION
   ```

4. **Build and push the new image.**

   ```bash
   gcloud builds submit --config cloudbuild.yaml .
   DIGEST=$(gcloud artifacts docker images describe $IMAGE:latest \
     --format="value(image_summary.digest)")
   ```

   Deploy by digest, not `:latest`, so you know exactly which build is running.

5. **Deploy the image and the new env vars in one command.** Use `--update-env-vars`, not `--set-env-vars`. `--set-env-vars` replaces the whole list and would delete the 7 existing secrets.

   ```bash
   gcloud run deploy $SERVICE --region $REGION \
     --image $IMAGE@$DIGEST \
     --update-env-vars CHAT_API_KEY=$CHAT_API_KEY,SESSION_TOKEN_SECRET=$SESSION_TOKEN_SECRET
   ```

   Doing both in one revision avoids a window where the new code runs without its secrets.

6. **Check that the service now has all 9 env vars.** This prints names only.

   ```bash
   gcloud run services describe $SERVICE --region $REGION \
     --format="value(spec.template.spec.containers[0].env[].name)"
   ```

7. **Smoke test against the deployed URL.**

   ```bash
   URL=$(gcloud run services describe $SERVICE --region $REGION --format="value(status.url)")
   curl -s $URL/health                                   # {"status":"ok","db":"ok"}, no "detail"
   curl -s -o /dev/null -w "%{http_code}\n" -X POST $URL/chat \
     -H "Content-Type: application/json" -d '{"query":"hi"}'          # 401
   curl -s -o /dev/null -w "%{http_code}\n" -X POST $URL/chat \
     -H "Authorization: Bearer $CHAT_API_KEY" \
     -H "Content-Type: application/json" -d '{"query":"hi"}'          # 200
   curl -s -X POST $URL/auth/session \
     -H "Content-Type: application/json" -d '{"session_id":"smoke-test"}'  # {"token":...,"expires_at":...}
   ```

   Then open `$URL` in a browser and ask a starter question. It must be answered.

8. **Check the keep-alive job.** No change is needed because `/health` stays open. Confirm the next run succeeds:

   ```bash
   gcloud scheduler jobs run rag-demo-keepalive --location $REGION
   gcloud logging read 'resource.type="cloud_run_revision" AND httpRequest.requestUrl:"/health"' \
     --limit 3 --format="value(httpRequest.status)"                   # 200
   ```

9. **Update local and eval setups.** Add `CHAT_API_KEY` and `SESSION_TOKEN_SECRET` to every developer's `.env`. Local values can be any strings; `SESSION_TOKEN_SECRET` must be at least 32 bytes. Run evals against prod with `CHAT_API_KEY=<prod key> python scripts/eval.py --base-url $URL`.

### Rollback

Send all traffic back to the previous revision. The old code ignores the new env vars, so they can stay.

```bash
gcloud run services update-traffic $SERVICE --region $REGION --to-revisions=$PREV_REVISION=100
```

The next `gcloud run deploy` moves traffic to the latest revision again.

### Rotating a secret

```bash
gcloud run services update $SERVICE --region $REGION --update-env-vars CHAT_API_KEY=<new value>
```

This creates a new revision with the same image. Rotating `CHAT_API_KEY` breaks eval runs until operators get the new key. Rotating `SESSION_TOKEN_SECRET` signs every widget out once, and the widget reconnects on its own.

### TODO (out of scope for this change)

* **Move all secrets to Secret Manager.** Enable `secretmanager.googleapis.com`, create one secret for each of the 9 values, grant `roles/secretmanager.secretAccessor` to the runtime service account, and switch the service to `--update-secrets NAME=secret:latest` (then `--remove-env-vars` for the plain values). Today the design doc says Secret Manager is used, but it is not.
* **Use a dedicated runtime service account** instead of the default compute SA, which has broad project permissions.
* **Fix the keep-alive YAML.** `deploy/cloud-scheduler-keepalive.yaml` says every 72 h. The live job runs every 10 minutes. Make the repo match the live job, or change the job.

## Acceptance

| ID | Done when | Proves | How to check |
|---|---|---|---|
| AC-1 | `POST /auth/session` with a valid `session_id` returns `200` with a `token` and an `expires_at` that is `ttl` seconds ahead. | J-1 | API test |
| AC-2 | `/ws/{sid}` with subprotocols `["bearer", <token for sid>]` is accepted with subprotocol `bearer`, and a message returns an answer. | J-1 | WebSocket test with `ainvoke_graph` mocked |
| AC-3 | Widget in a browser: page loads, a question is answered, and DevTools shows the token request and the WS subprotocol with no token in the URL. | J-1 | Browser flow on local server |
| AC-4 | With the clock moved past `exp`, the next WS message closes the socket with code `4401` and `ainvoke_graph` is not called. | J-2 | WebSocket test with injected clock |
| AC-5 | After a `4401` close, the widget gets a new token, reconnects and the resent question is answered. | J-2 | Browser flow with `session_token_ttl_seconds: 30` |
| AC-6 | `POST /chat` with `Authorization: Bearer <CHAT_API_KEY>` returns `200`. | J-3 | API test |
| AC-7 | `scripts/eval.py --api-key <key>` against a local server completes. Without a key, it exits with a clear error before sending requests. | J-3 | Command run |
| AC-8 | `POST /chat` returns `401` with `WWW-Authenticate: Bearer` for each case: no header, wrong key, malformed token, tampered signature, expired token, token for another `session_id`, token with empty `session_id`. `ainvoke_graph` is never called. | J-4 | Parametrized API test |
| AC-9 | Opening `/ws/{sid}` with no subprotocol, a bad token, or a token for another `sid` fails the handshake, and `ainvoke_graph` is never called. | J-5 | WebSocket test |
| AC-10 | With `token_requests_per_minute: 2`, the third `POST /auth/session` from one client returns `429`. | J-6 | API test |
| AC-11 | `GET /health` with no credential and a failing DB returns `200` `{"status": "ok", "db": "error"}` with no `detail` key. | J-7 | Update `test_health_reports_db_error` |
| AC-12 | `load_config()` raises `ValueError` when `CHAT_API_KEY` or `SESSION_TOKEN_SECRET` is missing, or when the secret is under 32 bytes. | J-3, J-4 | Config test |
| AC-13 | `/admin/upload` key check uses `hmac.compare_digest`, and the existing upload tests still pass. | J-4 | Existing tests plus code review |
| AC-14 | No token, API key or secret appears in log output during the tests above. | J-4, J-5 | Test with `caplog` asserting the values are absent |
| AC-15 | On the deployed service: `/chat` with no credential returns `401`, with `CHAT_API_KEY` returns `200`, the widget answers a question, the service has 9 env vars, and `rag-demo-keepalive` still gets `200`. | J-1, J-3, J-4, J-7 | Deployment steps 6–8 |

## Open decisions

None.
