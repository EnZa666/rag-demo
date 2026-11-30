// ── Connection: token, WebSocket, pending message, backoff (PER-11, PER-21) ──
// The one place the chat talks to the server (PER-49). No DOM code: the UI
// gets everything through the callbacks below. The rules (token per connect,
// resend once after 4401, backoff) are covered by
// tests/widget_browser/test_widget_reconnect.py and test_widget_socket_lifecycle.py.

// Every connect() first asks POST /auth/session for a token (10 per minute
// per IP), so failed connects back off: 3 s, 6 s, 12 s … up to 60 s. That
// keeps a reconnect loop against a down or rejecting server to about five
// token requests in its first minute, and fewer after that.
const RETRY_BASE_MS = 3000;
const RETRY_MAX_MS = 60000;
const STABLE_MS = 60000;      // a socket open this long resets the backoff
const CLOSE_TOKEN_EXPIRED = 4401;

// ── Reachability (PER-18) ────────────────────────────────────────────────
export const STATUS_CONNECTING = 'Connecting…';
export const STATUS_CONNECTED = 'Connected';
export const STATUS_RETRYING = 'Can’t reach support — retrying…';
export const STATUS_UNAVAILABLE = 'Chat is unavailable on this site.';
export const STATUS_ERROR = 'Connection error';

/**
 * What the widget sends: one question with its corpus and transcript.
 * `stream: true` asks /ws for progress events, then the sources and the
 * answer text as it is written, before the answer itself (PER-51, PER-54).
 */
export interface OutgoingMessage {
  query: string;
  corpus_id: string;
  transcript: string;
  stream: true;
}

/** A progress step of a streamed turn (`{"type": "status", "stage": …}`). */
export type ProgressStage = 'retrieving' | 'generating';
const PROGRESS_STAGES: readonly unknown[] = ['retrieving', 'generating'] satisfies ProgressStage[];

/**
 * The answer: a `{"type": "final"}` message, or a message with no `type`
 * field (an older server, or a client that did not ask to stream). Fields are
 * as the server sent them, unchecked: the UI converts them.
 */
export interface AnswerMessage {
  type?: unknown;
  answer?: unknown;
  citations?: unknown;
  refusal?: unknown;
  escalated?: unknown;
}

export interface ConnectionCallbacks {
  /** An answer arrived for the pending message (which is now cleared). */
  onAnswer(answer: AnswerMessage): void;
  /** The server reached a step of the pending message; it is still pending. */
  onProgress(stage: ProgressStage): void;
  /** The sources of the answer being written (a preview; the answer decides). */
  onSources(citations: string[]): void;
  /** The next piece of the answer being written (a preview; the answer decides). */
  onToken(text: string): void;
  /**
   * The socket that carried the pending message closed before its answer, so
   * any preview of that answer (sources, text) is void. Called before the
   * message is resent (after 4401) or handed back (onPendingReturned).
   */
  onStreamDropped(): void;
  /** Status line text; `ok` false shows it as an error. */
  onStatus(text: string, ok: boolean): void;
  /** A socket opened (true) or went away (false): only then can a message be sent. */
  onConnectedChange(connected: boolean): void;
  /**
   * The pending message is no longer pending and was not answered (the socket
   * closed after carrying it); its query goes back to the user to resend.
   */
  onPendingReturned(query: string): void;
  /** A message arrived that is not JSON; the pending message stays pending. */
  onUnreadableMessage(): void;
}

export interface ConnectionOptions {
  apiUrl: string;
  sessionId: string;
  /** Whether anyone is looking at the chat (panel open, tab visible). */
  isActive(): boolean;
  callbacks: ConnectionCallbacks;
}

export interface Connection {
  /** Sends a message if a socket is open and nothing is pending; returns whether it did. */
  send(message: OutgoingMessage): boolean;
  /** Whether send() would send now. */
  canSend(): boolean;
  /** Whether a message is sent and not yet answered. */
  hasPending(): boolean;
  /** Bring the connection in line with "open or visible" (call on every change). */
  sync(): void;
}

export function createConnection({ apiUrl, sessionId, isActive, callbacks }: ConnectionOptions): Connection {
  const {
    onAnswer, onProgress, onSources, onToken, onStreamDropped,
    onStatus, onConnectedChange, onPendingReturned, onUnreadableMessage,
  } = callbacks;
  const setStatus = (text: string, ok = true): void => onStatus(text, ok);

  let ws: WebSocket | null = null;
  let pending: OutgoingMessage | null = null;   // message sent but not yet answered
  let failures = 0;             // consecutive connections that ended badly
  let expiredResends = 0;       // 4401 closes since the last answer
  let reconnectTimer: ReturnType<typeof setTimeout> | null = null;

  // A token request blocked by CORS looks like any network error. So when the
  // API is on another origin and the very first token request fails that way,
  // the site is taken to be not allowed: show J-8 and stop retrying.
  const crossOrigin = new URL(apiUrl).origin !== location.origin;
  let firstAttempt = true;
  let unavailable = false;

  async function fetchToken(): Promise<string> {
    const resp = await fetch(`${apiUrl}/auth/session`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ session_id: sessionId }),
    });
    if (!resp.ok) throw new Error(`token request failed (${resp.status})`);
    return (await resp.json()).token;
  }

  function scheduleConnect(delayMs: number): void {
    if (reconnectTimer !== null) return;  // never run two reconnects at once
    reconnectTimer = setTimeout(() => {
      reconnectTimer = null;
      void connect();
    }, delayMs);
  }

  function retryLater(): void {
    setStatus(STATUS_RETRYING, false);
    const delay = Math.min(RETRY_BASE_MS * 2 ** failures, RETRY_MAX_MS);
    failures += 1;
    scheduleConnect(delay);
  }

  // After a close other than 4401 the server may already have answered the
  // pending message, so it is not resent (that could answer it twice). It goes
  // back to the user to send again.
  function returnPendingToUser(): void {
    if (!pending) return;
    const { query } = pending;
    pending = null;
    onPendingReturned(query);
  }

  // ── Open only while needed (PER-21) ──────────────────────────────────────
  // A socket is wanted while the chat is active (panel open, tab visible), or
  // while an answer is still on its way: that answer must arrive (and set the
  // unread dot if the panel is closed) before the socket goes.
  let connecting = false;       // a token request is in flight

  function wanted(): boolean {
    return isActive() || pending !== null;
  }

  // Bring the connection in line with wanted(). A close made here is not a
  // failure: the socket is detached first, so its onclose does nothing (no
  // retry, no backoff, no question handed back, no "retrying" status).
  // A reconnect timer already running is left alone, so reopening the panel
  // never skips the backoff; it stops by itself if nobody wants it then.
  function sync(): void {
    if (wanted()) {
      if (!ws && !connecting && reconnectTimer === null && !unavailable) void connect();
      return;
    }
    if (ws) {
      const sock = ws;
      ws = null;
      onConnectedChange(false);
      setStatus(STATUS_CONNECTING);  // shown again when the panel reopens
      sock.close(1000);
    }
  }

  async function connect(): Promise<void> {
    if (unavailable || !wanted()) return;
    connecting = true;
    setStatus(STATUS_CONNECTING);
    const first = firstAttempt;
    firstAttempt = false;
    let token: string;
    try {
      token = await fetchToken();
    } catch (err) {
      connecting = false;
      // fetch() rejects with a TypeError on network errors, CORS included;
      // HTTP errors (429, 5xx) are thrown by fetchToken as plain Errors.
      if (first && crossOrigin && err instanceof TypeError) {
        unavailable = true;
        setStatus(STATUS_UNAVAILABLE, false);
        return;
      }
      retryLater();
      return;
    }
    connecting = false;
    if (!wanted()) return;  // closed or hidden while the token was on its way

    const wsUrl = apiUrl.replace(/^http/, 'ws');
    // The token travels as a subprotocol, never in the URL: URLs end up in
    // access logs. The server answers with the "bearer" subprotocol only.
    const sock = new WebSocket(`${wsUrl}/ws/${sessionId}`, ['bearer', token]);
    ws = sock;
    let openedAt: number | null = null;

    sock.onopen = () => {
      if (sock !== ws) return;
      openedAt = Date.now();
      onConnectedChange(true);
      setStatus(STATUS_CONNECTED);
      // A message is only still pending here after a 4401 close (the server
      // did not process it), possibly followed by connects that never opened,
      // so sending it again cannot answer it twice.
      if (pending) sock.send(JSON.stringify(pending));
    };

    sock.onclose = (evt) => {
      if (sock !== ws) return;
      ws = null;
      onConnectedChange(false);
      if (openedAt !== null && Date.now() - openedAt >= STABLE_MS) failures = 0;
      if (pending && openedAt !== null) onStreamDropped();

      if (evt.code === CLOSE_TOKEN_EXPIRED) {
        expiredResends += 1;
        if (expiredResends === 1) {
          // Token expired: get a new one and resend right away.
          setStatus(STATUS_CONNECTING);
          scheduleConnect(0);
          return;
        }
        // Repeated 4401 with no answer in between: back off, keep the message.
      } else if (pending && openedAt !== null) {
        returnPendingToUser();
      }
      // A socket that never opened never carried the pending message, so it
      // stays pending and is sent once a later connection opens.
      retryLater();
    };

    sock.onerror = () => {
      if (sock === ws) setStatus(STATUS_ERROR, false);
    };

    sock.onmessage = (evt) => {
      if (sock !== ws) return;
      let data: AnswerMessage | null;
      try {
        data = JSON.parse(evt.data);
      } catch {
        data = null;
      }
      if (data === null) {
        onUnreadableMessage();
        return;
      }
      const type = typeof data === 'object' && 'type' in data ? data.type : undefined;
      if (type === 'status') {
        const stage = (data as { stage?: unknown }).stage;
        if (pending && PROGRESS_STAGES.includes(stage)) onProgress(stage as ProgressStage);
        return;
      }
      if (type === 'sources') {
        const citations = (data as { citations?: unknown }).citations;
        if (pending && Array.isArray(citations)) onSources(citations.map(String));
        return;
      }
      if (type === 'token') {
        const text = (data as { text?: unknown }).text;
        if (pending && typeof text === 'string') onToken(text);
        return;
      }
      // Any other typed event is unknown here and ignored; only `final` (or no
      // `type`) answers the pending message.
      if (type !== undefined && type !== 'final') return;
      pending = null;
      failures = 0;
      expiredResends = 0;
      onAnswer(data);
      sync();  // the answer was the last reason to keep a hidden chat open
    };
  }

  function canSend(): boolean {
    return pending === null && ws !== null && ws.readyState === WebSocket.OPEN;
  }

  function send(message: OutgoingMessage): boolean {
    if (!canSend() || !ws) return false;
    pending = message;
    ws.send(JSON.stringify(message));
    return true;
  }

  return {
    send,
    canSend,
    hasPending: () => pending !== null,
    sync,
  };
}
