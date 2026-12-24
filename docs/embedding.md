# Embedding the chat widget

How a site owner adds the chat widget to their pages, how to host the backend for it, and what a Content Security Policy must allow. For the widget's full behaviour, see [`docs/floating-widget/spec.md`](floating-widget/spec.md). For the credentials the widget uses, see [API and auth](../README.md#api-and-auth) in the README.

## The script tag

The chat is a floating widget that a site owner adds to any page with one script tag. A launcher button sits in a corner; clicking it opens the chat panel, which can be enlarged or minimised and fills the screen on phones. The widget renders in a Shadow DOM, so the page's CSS and the widget's CSS cannot affect each other. While an answer is on its way, the panel shows "Searching documents…" and "Writing answer…", then the source chips, then the answer text as it is written; a "jump to latest" arrow appears when the visitor has scrolled up from the newest message.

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
| `data-rag-widget` | Yes | — | Marks the tag. Only one widget per page; extra tags are ignored with a console warning. |
| `data-api-url` | No | The page's origin | Absolute `http(s)` URL of the backend; may include a path (`https://www.client.com/api`). A trailing `/` is removed. Every API URL (`/auth/session`, `/chat/stream`) is built from it. |
| `data-position` | No | `bottom-right` | `bottom-right` or `bottom-left`. |
| `data-offset` | No | `20` | Whole pixels, 0–200, from the bottom and the side. |
| `data-title` | No | `Support` | Plain text, never HTML. Also the panel's accessible name. |
| `data-primary-color` | No | `#1a1a2e` | `#rgb` or `#rrggbb`. Used for the launcher, header, user bubbles and Send button. |
| `data-greeting` | No | Built-in greeting | Plain text, never HTML. |
| `data-slack-join-url` | No | None (link hidden) | `https` URL for the "Join demo Slack workspace" footer link. Do not link to a workspace that receives escalations: they contain visitors' conversations. |

An invalid value falls back to its default and logs one console warning.

The widget keeps nothing open between answers. It makes no network calls until the panel is opened; then it gets a session token, and each question is one `POST /chat/stream` request whose answer streams back and then ends. An answer still on its way when the panel is minimised or the tab is hidden still arrives. When the panel opens or the tab comes back, including on the next page of a tab where it was left open, the widget gets a token again if it has none. The open state, chosen corpus and the last 50 messages are kept for the browser tab (`sessionStorage`), so they survive moving between pages of the site.

The widget needs no secret. It asks `POST /auth/session` for a short-lived session token and sends it as `Authorization: Bearer <token>` with each question, getting a new one first when the token expires within a minute. If the server answers `401`, the widget gets a new token and sends the question once more; a second `401`, a `429` ("Too many messages. Wait a minute and try again.") or any other failure puts the question back in the input.

The widget is a React app in TypeScript, in `widget/`. `cd widget && npm ci && npm run build` (Node 26) builds it with Vite into `static/widget/`: two files with fixed names, `rag-widget.js` (one ES module with React, marked and DOMPurify bundled in; CI keeps it at or under 105 KB gzipped) and `rag-widget.css`. That folder is not committed, so build it before serving; the Docker image builds it for you. The backend serves it at `/widget/`, and you can also copy the two files to any static host or CDN, side by side.

## Hosting setups

**Reverse proxy (recommended).** Route a path on your site, such as `https://www.client.com/api/*`, to the backend and set `data-api-url="https://www.client.com/api"`. The widget and the API are then on the same origin, so no CORS setting is needed and the backend can stay on a private network behind the proxy. Leave `CORS_ALLOWED_ORIGINS` empty. For per-visitor rate limits, set `TRUSTED_PROXY_HOPS` to the number of proxies that append to `X-Forwarded-For` (your proxy, plus one if the backend runs on Cloud Run).

The proxy must not buffer responses from `/chat/stream`, or the answer arrives all at once instead of as it is written. The backend sends `X-Accel-Buffering: no`, which nginx honours; for other proxies, turn response buffering off for that path.

**API on a subdomain.** Set `data-api-url="https://api.client.com"` and list every site that embeds the widget in the backend's environment:

```bash
CORS_ALLOWED_ORIGINS=https://www.client.com,https://client.com
```

Each entry is an exact origin (`scheme://host[:port]`, no path; `*` is rejected). Only listed origins get CORS headers on `POST /auth/session`, `POST /chat` and `POST /chat/stream`, so the browser blocks the widget's calls from any other site. On a site that is not listed, the widget shows "Chat is unavailable on this site." and sends nothing.

The live demo serves the sample page, the widget and the API from the same Cloud Run service, so it is same-origin and needs neither.

## Content Security Policy

If your pages send a `Content-Security-Policy` header, allow the widget's origin in `script-src` (and in `style-src`, because the widget loads its stylesheet, `rag-widget.css`, from the same folder), and the API's `https:` origin in `connect-src`; the widget talks to the API over HTTPS only. For example, with the widget and API on `https://api.client.com`:

```
Content-Security-Policy: script-src 'self' https://api.client.com; style-src 'self' https://api.client.com; connect-src 'self' https://api.client.com
```

With the reverse-proxy setup, `'self'` already covers the widget, its stylesheet and the API. `tests/widget_browser/test_widget_csp.py` checks both the example policy above and `'self'` alone in Chromium: the server sends the policy header and the widget's real `POST /chat/stream` request reaches it. The widget needs no `'unsafe-inline'`: it has no inline `<style>` and no `style` attributes; it sets its positioning and colours as CSS custom properties through the CSSOM, which CSP does not block, and its stylesheet is a separate file, not a `data:` URL. The only HTML built from server data is an answer, always rendered as `DOMPurify.sanitize(marked.parse(answer))`; every other text is escaped by React.
