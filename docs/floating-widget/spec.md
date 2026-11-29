# Embeddable floating chat widget

* Author: Michael Massicks
* Status: Draft
* Date: 2026-11-26

## Problem

The chat is a fixed box that fills the page at `/`. It cannot be put on any other website, opened from an icon, minimised or enlarged. This demo is sold as a whole: the client hosts the backend on their own platform and injects the widget into their own website. Today there is no way to do that, so the demo does not look or behave like the chatbot a buyer would ship.

## Goals

* A site owner adds the chat to any page with one `<script>` tag.
* Visitors see a launcher icon in a corner. Clicking it opens a compact chat panel. An enlarge button makes the panel larger, and a minimise button closes it to the launcher.
* The widget works when the API is on the same site (behind a reverse proxy) and when it is on a different subdomain.
* The host page's CSS cannot break the widget, and the widget's CSS cannot change the host page.
* The site owner can set the corner, offset, title, main colour, greeting and API URL from the script tag.
* The open state, chosen corpus and conversation survive page navigation within the same browser tab.

## Non-goals

* Browser fullscreen (Fullscreen API).
* Visitors dragging or moving the widget.
* Embedding on sites owned by someone other than the backend owner (multi-tenant hosting, per-customer keys).
* A build toolchain (bundler, npm). The widget stays plain JavaScript.
* Theming beyond title, colour and greeting (fonts, icons, corpus labels).
* Streaming responses, file uploads or other new chat features.
* Changes to the agent, retrieval or escalation.

## User journeys

### J-1: Site owner embeds the widget

* Given: a site owner hosts the backend and has a web page.
* When: they add the script tag (with optional `data-*` settings) to the page.
* Then: a launcher icon appears in the chosen corner, styled with their colour. Nothing else on their page changes.

### J-2: Visitor opens and chats

* Given: a visitor on a page with the widget, with the panel closed.
* When: they click the launcher.
* Then: a compact panel opens above the launcher, with the title, greeting, corpus switcher and starter questions. The input has focus. The widget connects and answers questions with citations, as today.

### J-3: Visitor enlarges and shrinks the panel

* Given: the compact panel is open.
* When: they click the enlarge arrows.
* Then: the panel grows to a large size, still docked in the same corner, and the conversation stays. Clicking the shrink arrows returns it to compact.

### J-4: Visitor minimises the panel

* Given: the panel is open (compact or large).
* When: they click minimise, or press `Esc` in the compact panel.
* Then: the panel closes and only the launcher shows. Focus returns to the launcher. Pressing `Esc` in the large panel first shrinks it to compact.

### J-5: Reply arrives while minimised

* Given: the visitor sent a question and then minimised the panel.
* When: the answer arrives.
* Then: the launcher shows an unread dot. Opening the panel shows the answer and clears the dot.

### J-6: Visitor moves to another page

* Given: a visitor with an open panel and a conversation on page A.
* When: they go to page B on the same site in the same tab.
* Then: the panel is in the same state (closed, compact or large), with the same corpus and the earlier messages shown.

### J-7: Visitor on a phone

* Given: a viewport narrower than 640 px.
* When: the visitor opens the widget.
* Then: the panel fills the whole screen, and the enlarge button is hidden. Minimise returns to the launcher.

### J-8: Widget on a site the API does not allow

* Given: the API is on a different origin, and the page's origin is not in `CORS_ALLOWED_ORIGINS`.
* When: a visitor opens the widget.
* Then: the token request is blocked by the browser, and the WebSocket handshake is refused. The panel shows "Chat is unavailable on this site." and no question is sent.

### J-9: API is unreachable

* Given: the API is down or still starting.
* When: a visitor opens the widget.
* Then: the status line shows "Connecting…", then "Can't reach support — retrying…", and the widget keeps retrying, starting at 3 seconds and backing off to at most 60 seconds (the `POST /auth/session` limit is 10 per minute). The input stays disabled until it connects.

### J-10: Bad settings on the script tag

* Given: the script tag has an unknown `data-position` or an invalid `data-primary-color`.
* When: the page loads.
* Then: the widget uses the default for that setting and logs one warning to the browser console.

## Technical design

```mermaid
sequenceDiagram
    actor V as Visitor
    participant H as Host page (client site)
    participant W as Widget (Shadow DOM)
    participant API as FastAPI (client backend)

    H->>W: <script type="module" data-rag-widget ...> loads bundle
    W->>W: Read data-* settings, restore state from sessionStorage
    W-->>V: Launcher icon in chosen corner
    V->>W: Click launcher
    W->>API: POST {apiUrl}/auth/session (Origin: host site)
    alt Origin allowed (same origin, or listed in CORS_ALLOWED_ORIGINS)
        API-->>W: {token, expires_at} + CORS headers
        W->>API: WS {apiUrl}/ws/{session_id}, subprotocols [bearer, token]
        API->>API: Check Origin against allow-list, verify token
        API-->>W: Accept
        V->>W: Ask question
        W->>API: {query, corpus_id, transcript}
        API-->>W: {answer, citations, ...}
        W->>W: Sanitise and render, save to sessionStorage
        W-->>V: Answer (or unread dot if minimised)
    else Origin not allowed
        API-->>W: No CORS headers (browser blocks) / WS refused
        W-->>V: "Chat is unavailable on this site."
    end
    V->>W: Enlarge / shrink / minimise
    W->>W: Change panel state, save to sessionStorage
```

### Embed contract

```html
<script type="module"
        src="https://<widget host>/widget/rag-widget.js"
        data-rag-widget
        data-api-url="https://api.client.com"
        data-position="bottom-right"
        data-offset="20"
        data-title="Meridian Labs Support"
        data-primary-color="#1a1a2e"
        data-greeting="Hello! Ask me anything…"
        data-slack-join-url="https://join.slack.com/..."></script>
```

| Attribute | Required | Default | Rule |
|---|---|---|---|
| `data-rag-widget` | Yes | — | Marks the tag. Module scripts have no `document.currentScript`, so the widget finds its settings with this attribute. |
| `data-api-url` | No | Host page origin (`location.origin`) | Absolute `http(s)` URL; may include a path (`https://www.client.com/api`). Trailing `/` removed. `ws(s)` URL built from it. |
| `data-position` | No | `bottom-right` | `bottom-right` or `bottom-left`. |
| `data-offset` | No | `20` | Integer pixels, 0–200, from the bottom and the side. |
| `data-title` | No | `Support` | Plain text. Never parsed as HTML. |
| `data-primary-color` | No | `#1a1a2e` | `#rgb` or `#rrggbb`. Used for the launcher, header, user bubbles and send button. |
| `data-greeting` | No | Current greeting text | Plain text. |
| `data-slack-join-url` | No | None (footer link hidden) | `https` URL. Replaces the `slack-join-url` meta tag. |

Only one widget per page. A second tag is ignored, with a console warning.

### Widget bundle

* Served as static files at `/widget/` by the FastAPI app, and copyable to any static host or CDN. Files: `rag-widget.js` (one ES module) and its CSS. Since PER-46 the source is a React app in `widget/`, built by Vite with `marked` and `DOMPurify` bundled in; there is no `vendor/` folder. No CDN at runtime, no globals added to `window`. Size budget: `rag-widget.js` at most 105 KB gzipped, checked in CI (PER-50: the owner raised the PER-46 budget from 90 KB because React plus react-dom is about 69 KB gzipped, not the estimated 45 KB).
* Renders into one host element (`<div id="rag-widget-root">`) appended to `<body>`, with an open Shadow DOM. All widget CSS lives inside the shadow root. The host element has `position: fixed` and `z-index: 2147483000`.
* `data-primary-color` sets a CSS custom property inside the shadow root.
* Assistant answers are rendered with `DOMPurify.sanitize(marked.parse(...))`, as today. The widget now runs inside the client's page, so an XSS here hits the client's origin. Never use `innerHTML` for any other value.

### Panel states

| State | Shows | Size (viewport ≥ 640 px) | Size (< 640 px) |
|---|---|---|---|
| `closed` | Launcher only | 56 px round button | Same |
| `compact` | Panel above launcher; header has enlarge and minimise buttons | 380 × min(600, viewport height − 2 × offset − 72) px | Full viewport |
| `large` | Same panel, shrink instead of enlarge | min(720, viewport width − 2 × offset) × min(85vh, 900) px | Full viewport (enlarge hidden) |

Transitions: launcher click `closed → compact`; enlarge `compact → large`; shrink `large → compact`; minimise `compact|large → closed`; `Esc`: `large → compact`, `compact → closed`. The launcher is hidden while the panel is open on phones, and shown otherwise.

Accessibility: the launcher is a `<button>` with `aria-label="Open chat"` and `aria-expanded`. While a reply is unread (J-5), its label is `"Open chat (new reply)"`, so screen-reader users learn about the reply that the dot shows visually; opening the panel clears both. The panel is a `role="dialog"` with `aria-label` set to the title. Focus moves to the input on open and back to the launcher on close. All buttons have labels and work with the keyboard.

### State in `sessionStorage`

Keys are on the host page's origin and namespaced:

| Key | Value |
|---|---|
| `rag_widget.session_id` | UUID, created on first load |
| `rag_widget.state` | `closed` \| `compact` \| `large` (default `closed`) |
| `rag_widget.corpus` | Active corpus id |
| `rag_widget.messages` | JSON list of `{role, content, citations, refusal, escalated}`, last 50 only |
| `rag_widget.transcript` | Transcript string sent to the API, as today |
| `rag_widget.unread` | `true` \| `false` |

Switching corpus clears `messages` and `transcript`, as today. Corrupt JSON in storage is discarded and the key is reset.

### Connection

* The widget connects only when the panel is first opened in a page view, or on page load when the saved state is `compact` or `large`. A closed widget makes no network calls.
* The socket is kept only while the panel is open and the tab is visible (PER-21). Minimising the panel or hiding the tab closes it, after any pending answer has arrived; opening the panel or showing the tab reconnects. This close is not a failure: no retry, backoff or retrying message.
* The token and WebSocket flow is the one in [API auth spec](../api-auth/spec.md) (`POST /auth/session`, subprotocols `["bearer", token]`, `4401` handling), with every URL built from `data-api-url`.
* A WebSocket error or a failed token request shows the J-9 message and retries, starting at 3 seconds and backing off to at most 60 seconds. A token request blocked by CORS cannot be told apart from a network error in the browser. So when the API origin differs from the page origin and the first attempt fails with a network error, show the J-8 message and stop retrying.

### API changes

New env var, read in `src/config.py` into `AppConfig.cors_allowed_origins: list[str]`:

| Variable | Required | Default | Rule |
|---|---|---|---|
| `CORS_ALLOWED_ORIGINS` | No | Empty | Comma-separated origins, e.g. `https://www.client.com,https://client.com`. Each must be `scheme://host[:port]` with no path. `*` is rejected with `ValueError`. |

* **HTTP.** When the list is not empty, add FastAPI `CORSMiddleware` with `allow_origins` = the list, `allow_methods=["POST"]`, `allow_headers=["Authorization", "Content-Type"]` and `allow_credentials=False`. When it is empty, add no CORS headers (same-origin only).
* **WebSocket.** Browsers do not apply CORS to WebSockets, so `/ws/{session_id}` checks the `Origin` header before `accept()`. Accept if there is no `Origin` header (a non-browser client, which still needs a credential), or if `Origin` equals the API's own origin (from the request's scheme and `Host`), or if it is in the list. Otherwise close before accept (the client sees 403). Behind Cloud Run the scheme comes from `X-Forwarded-Proto`, so run uvicorn with `--proxy-headers`.
* **Static.** Mount `static/widget/` at `/widget`. `/` serves a sample host page: a simple fictional "Meridian Labs" site with the embed snippet, replacing the full-page chat. `/static` stays for that page's own assets.
* This replaces the "no `Origin` check" decision in the API auth spec. That spec's decision row is updated to point here.

### Hosting

* **Reverse proxy (recommended for clients).** The client routes `https://www.client.com/api/*` to the backend and sets `data-api-url="https://www.client.com/api"`. Same origin, so `CORS_ALLOWED_ORIGINS` stays empty. The backend can stay on a private network behind the proxy.
* **API on a subdomain.** `data-api-url="https://api.client.com"` and `CORS_ALLOWED_ORIGINS=https://www.client.com`.
* **Our Cloud Run demo.** The sample page, the widget and the API are all on the `rag-demo` service, so everything is same-origin. No infra change. The deploy is the normal one; the only Dockerfile change is adding `--proxy-headers` to the uvicorn command.

### ARCHITECTURE.md changes

Update the clients box in section 2, the WebSocket flow in section 3.1 (widget is now an embedded module calling `data-api-url`), the routes in section 4 (`/` sample page, `/widget`), the `static/` row, the env var table (`CORS_ALLOWED_ORIGINS`), and the "New corpus" extension point (the button now lives in the widget bundle, not `static/index.html`).

### Testing seams

* **API (pytest + `TestClient`).** Test CORS preflight and response headers on `/auth/session` and `/chat` with the list empty and set. Test the WebSocket `Origin` check (none, same, listed, other). Test that `CORS_ALLOWED_ORIGINS` parsing rejects `*` and paths. Do not mock `CORSMiddleware` or the origin check.
* **Widget (browser tests with Playwright for Python, new dev dependency).** Load a test host page from a local static server on one port, with the widget pointed at a second port. Stub `POST /auth/session` with `page.route` and the WebSocket with `page.route_web_socket`, so no backend or LLM is needed. Do not stub the widget's own modules, DOMPurify or `sessionStorage`. Check DOM state through the shadow root.
* **Manual.** A real end-to-end chat on the local server and on the deployed service, in a desktop browser and a phone-sized viewport.

## Decisions

| Decision | Chosen | Instead of | Why | Cost |
|---|---|---|---|---|
| Who hosts what | The owner hosts the backend and the widget, and injects the widget into their own site | Multi-tenant SaaS widget | Matches how the demo is sold. | Each client runs their own backend. |
| Packaging | Standalone ES module bundle rendered in a Shadow DOM | Iframe served by the backend | Frontend separate from the backend, can live on any static host, and fits the host page naturally. | Needs CORS and a WebSocket origin check when the API is on another origin. The host page can still reach into an open shadow root. |
| Cross-origin support | Optional `CORS_ALLOWED_ORIGINS`; empty = same-origin only | Reverse proxy only, or CORS required | One code path covers both the reverse proxy and subdomain setups. | One more setting to explain. |
| Where the allow-list lives | Env var | `config.yaml` | `config.yaml` is baked into the image; each deployment needs its own list. | One more env var per deployment. |
| "Full screen" | Larger docked panel (LinkedIn style) | Browser Fullscreen API | What you asked for. Works everywhere, no permission prompts. | No true fullscreen. |
| Position | Owner picks bottom-right or bottom-left, plus offset | Visitor dragging, or any of 4 corners | Predictable, matches common chat products. | Visitors can't move it out of the way. |
| Branding | Title, colour, greeting from `data-*` | Full theme | Enough for a client to make it theirs. | Fonts and icons need code changes. |
| Libraries | ~~Vendored ES module copies of `marked` and `DOMPurify`~~ Superseded by PER-46: React app built by Vite, `marked` and `DOMPurify` from npm at pinned versions | cdnjs globals, or a bundler | No CDN dependency on client sites, no `window` globals, no build tool. (PER-46: the owner wants React; one dependency system; upgrades via the lockfile.) | Library updates are manual file swaps. (PER-46: a Node build step in CI, Docker and local dev.) |
| Conversation persistence | `sessionStorage`, last 50 messages | Memory only, or `localStorage` | Survives page changes in one tab; ends with the tab, like the server session. | Lost on a new tab. |
| When to connect | On first open | On page load | A closed widget costs no tokens, LLM calls or cold starts. | The first open waits for the connection. |
| Browser tests | Playwright for Python | Manual checks only | The widget has many states and no tests today. | New dev dependency and browser download in CI. |

## Risks and rollout

* **Depends on the API auth work.** This builds on the token and WebSocket code from PER-10 and PER-11, and replaces the old `widget.js` page script. Start after PER-11 is merged to avoid conflicting rewrites.
* **XSS on the client's site.** Answers are rendered inside the host page. Keep DOMPurify on every rendered answer and test it with a malicious answer (`<img onerror>`, `<script>`).
* **Host page conflicts.** A host page with a very high `z-index` element, or a strict Content Security Policy that blocks the widget's origin or `connect-src` to the API, can hide or break the widget. Document the CSP the client must allow: `script-src` and `connect-src` for the widget and API origins (including `wss:`).
* **Wrong origin behind proxies.** If the same-origin WebSocket check reads the wrong scheme, browsers get refused. `--proxy-headers` on uvicorn fixes this on Cloud Run. Test on the deployed service.
* **Visible change to the demo.** `/` changes from the full-page chat to a sample host page. Rollback is redeploying the previous revision (see the auth spec's rollback steps). No data changes.

## Acceptance

| ID | Done when | Proves | How to check |
|---|---|---|---|
| AC-1 | A page with only the snippet shows a launcher in the bottom-right, 20 px from the edges, and host page styles (for example `* { color: red !important; font-size: 30px }`) do not change the widget. Widget styles do not change the host page. | J-1 | Playwright |
| AC-2 | With `data-position="bottom-left"`, `data-offset="40"`, `data-title`, `data-primary-color="#c0392b"` and `data-greeting` set, the launcher is 40 px from the bottom-left, and the header, launcher and greeting use those values. | J-1 | Playwright |
| AC-3 | Clicking the launcher opens a compact panel with focus in the input, `aria-expanded="true"`, and a question gets an answer with citations. | J-2 | Playwright with stubbed API; manual on local server |
| AC-4 | A closed widget makes no requests to the API after page load. | J-2 | Playwright request log |
| AC-5 | Enlarge makes the panel large and docked in the same corner. Shrink returns it to compact. The messages are unchanged. | J-3 | Playwright |
| AC-6 | Minimise and `Esc` follow the transitions table, and focus returns to the launcher on close. | J-4 | Playwright |
| AC-7 | An answer that arrives while closed shows the unread dot. Opening the panel shows the answer and clears the dot. | J-5 | Playwright |
| AC-8 | After navigating to a second page on the same site, the state, corpus and messages are restored. Switching corpus clears the messages. | J-6 | Playwright |
| AC-9 | At 375 × 667, the open panel fills the viewport and the enlarge button is hidden. | J-7 | Playwright |
| AC-10 | With the API on another origin that is not allowed, the widget shows "Chat is unavailable on this site." and sends no question. | J-8 | Playwright with two local origins |
| AC-11 | With `CORS_ALLOWED_ORIGINS` empty, a cross-origin preflight to `/auth/session` gets no `Access-Control-Allow-Origin`. With it set to `https://www.client.com`, that origin gets the header and others do not. | J-8 | pytest |
| AC-12 | `/ws` accepts a handshake with no `Origin`, the API's own origin, or a listed origin, and refuses any other origin before accept. | J-8 | pytest |
| AC-13 | `CORS_ALLOWED_ORIGINS="*"` or a value with a path makes `load_config()` raise `ValueError`. | J-8 | pytest |
| AC-14 | With the API stubbed to fail, the status shows "Can't reach support — retrying…", the input is disabled, and it connects once the stub recovers. | J-9 | Playwright |
| AC-15 | `data-position="middle"` and `data-primary-color="red;}"` fall back to defaults and log one console warning each. | J-10 | Playwright console log |
| AC-16 | A stubbed answer containing `<img src=x onerror="window.__xss=1">` and `<script>` renders without running any script (`window.__xss` stays undefined). | J-2 | Playwright |
| AC-17 | On the deployed `rag-demo` service, `/` shows the sample page with the launcher, and a real question gets an answer on desktop and in a phone-sized viewport. | J-1, J-2, J-7 | Manual browser check after deploy |

## Open decisions

None.
