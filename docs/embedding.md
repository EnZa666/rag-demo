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
| `data-api-url` | No | The page's origin | Absolute `http(s)` URL of the backend; may include a path (`https://www.client.com/api`). A trailing `/` is removed. The WebSocket URL is built from it. |
| `data-position` | No | `bottom-right` | `bottom-right` or `bottom-left`. |
| `data-offset` | No | `20` | Whole pixels, 0–200, from the bottom and the side. |
| `data-title` | No | `Support` | Plain text, never HTML. Also the panel's accessible name. |
| `data-primary-color` | No | `#1a1a2e` | `#rgb` or `#rrggbb`. Used for the launcher, header, user bubbles and Send button. |
| `data-greeting` | No | Built-in greeting | Plain text, never HTML. |
| `data-slack-join-url` | No | None (link hidden) | `https` URL for the "Join demo Slack workspace" footer link. |

An invalid value falls back to its default and logs one console warning.

The widget holds its chat connection only while the panel is open and the tab is visible: it makes no network calls until the panel is opened, closes the connection when the panel is minimised or the tab is hidden (after any answer still on its way), and reconnects when the panel opens or the tab comes back, including on the next page of a tab where it was left open. The open state, chosen corpus and the last 50 messages are kept for the browser tab (`sessionStorage`), so they survive moving between pages of the site.

The widget needs no secret. Each time it connects, it first asks `POST /auth/session` for a short-lived session token and opens the chat socket with it.

The widget is a React app in TypeScript, in `widget/`. `cd widget && npm ci && npm run build` (Node 26) builds it with Vite into `static/widget/`: two files with fixed names, `rag-widget.js` (one ES module with React, marked and DOMPurify bundled in; CI keeps it at or under 105 KB gzipped) and `rag-widget.css`. That folder is not committed, so build it before serving; the Docker image builds it for you. The backend serves it at `/widget/`, and you can also copy the two files to any static host or CDN, side by side.

## Hosting setups

**Reverse proxy (recommended).** Route a path on your site, such as `https://www.client.com/api/*`, to the backend and set `data-api-url="https://www.client.com/api"`. The widget and the API are then on the same origin, so no CORS setting is needed and the backend can stay on a private network behind the proxy. Leave `CORS_ALLOWED_ORIGINS` empty. For per-visitor rate limits, set `TRUSTED_PROXY_HOPS` to the number of proxies that append to `X-Forwarded-For` (your proxy, plus one if the backend runs on Cloud Run).

The proxy must pass the `Host` header through unchanged and set `X-Forwarded-Proto` (`https` for an https site). The backend checks a chat socket's `Origin` against its own origin, which it builds from those two headers; if the proxy rewrites `Host` or drops `X-Forwarded-Proto`, the check fails and the socket is refused with `403`. If your proxy cannot keep `Host`, list the site's own origin in `CORS_ALLOWED_ORIGINS` instead (for example `https://www.client.com`).

**API on a subdomain.** Set `data-api-url="https://api.client.com"` and list every site that embeds the widget in the backend's environment:

```bash
CORS_ALLOWED_ORIGINS=https://www.client.com,https://client.com
```

Each entry is an exact origin (`scheme://host[:port]`, no path; `*` is rejected). Only listed origins get CORS headers on `POST /auth/session` and `POST /chat`, and `/ws` refuses any other browser origin before the handshake completes. On a site that is not listed, the widget shows "Chat is unavailable on this site." and sends nothing.

The live demo serves the sample page, the widget and the API from the same Cloud Run service, so it is same-origin and needs neither.

## Content Security Policy

If your pages send a `Content-Security-Policy` header, allow the widget's origin in `script-src` (and in `style-src`, because the widget loads its stylesheet, `rag-widget.css`, from the same folder), and the API in `connect-src`, including its `wss:` URL for the chat socket. For example, with the widget and API on `https://api.client.com`:

```
Content-Security-Policy: script-src 'self' https://api.client.com; style-src 'self' https://api.client.com; connect-src 'self' https://api.client.com wss://api.client.com
```

With the reverse-proxy setup, `'self'` already covers the widget, its stylesheet and the API, including the `wss:` chat socket: CSP Level 3 defines `'self'` to match `ws:`/`wss:` URLs on the page's own host. `tests/widget_browser/test_widget_csp.py` checks both the example policy above and `'self'` alone in Chromium: the server sends the policy header and the widget opens a real chat socket. The widget needs no `'unsafe-inline'`: it has no inline `<style>` and no `style` attributes; it sets its positioning and colours as CSS custom properties through the CSSOM, which CSP does not block, and its stylesheet is a separate file, not a `data:` URL. The only HTML built from server data is an answer, always rendered as `DOMPurify.sanitize(marked.parse(answer))`; every other text is escaped by React.
