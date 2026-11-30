// ── Connection: token, streamed answers, pending message, backoff ────────────
// The one place the chat talks to the server (PER-49). No DOM code: the UI
// gets everything through the callbacks below.
//
// Nothing stays open between answers (PER-61): opening the panel asks
// POST /auth/session for a token, and each question is one POST /chat/stream
// whose Server-Sent Events are read as they arrive. On Cloud Run an open
// request is a billed request, so an idle panel holds none. The rules are
// covered by tests/widget_browser/test_widget_reconnect.py and
// test_widget_stream.py.

// A failed token request is retried while the chat is active, backing off
// 3 s, 6 s, 12 s … up to 60 s. That keeps a retry loop against a down or
// rejecting server to about five token requests in its first minute (the
// endpoint allows 10 per minute per IP), and fewer after that.
const RETRY_BASE_MS = 3000;
const RETRY_MAX_MS = 60000;

// ── Reachability (PER-18) ────────────────────────────────────────────────
export const STATUS_CONNECTING = 'Connecting…';
export const STATUS_CONNECTED = 'Connected';
export const STATUS_RETRYING = 'Can’t reach support — retrying…';
export const STATUS_UNAVAILABLE = 'Chat is unavailable on this site.';
export const STATUS_ERROR = 'Connection error';

/** What the widget sends: one question with its corpus and transcript. */
export interface OutgoingMessage {
  query: string;
  corpus_id: string;
  transcript: string;
}

/** A progress step of a streamed turn (`{"type": "status", "stage": …}`). */
export type ProgressStage = 'retrieving' | 'generating';
const PROGRESS_STAGES: readonly unknown[] = ['retrieving', 'generating'] satisfies ProgressStage[];

/**
 * The answer: a `{"type": "final"}` event, or an event with no `type` field.
 * Fields are as the server sent them, unchecked: the UI converts them.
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
   * The stream that carried the pending message broke after some events, so
   * any preview of that answer (sources, text) is void. Called before the
   * message is handed back (onPendingReturned).
   */
  onStreamDropped(): void;
  /** Status line text; `ok` false shows it as an error. */
  onStatus(text: string, ok: boolean): void;
  /** A token is held (true): only then can a message be sent. */
  onConnectedChange(connected: boolean): void;
  /**
   * The pending message is no longer pending and was not answered (its
   * stream failed); its query goes back to the user to resend.
   */
  onPendingReturned(query: string): void;
  /** An event arrived that is not JSON; the pending message stays pending. */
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
  /** Sends a message if a token is held and nothing is pending; returns whether it did. */
  send(message: OutgoingMessage): boolean;
  /** Whether send() would send now. */
  canSend(): boolean;
  /** Whether a message is sent and not yet answered. */
  hasPending(): boolean;
  /** Start a token request if the chat is active and has none (call on every change). */
  sync(): void;
}

/**
 * An SSE reader: give it the body's text as it arrives, in any pieces; it
 * returns the `data` of each event completed so far. An event ends at a blank
 * line and may be split across pieces, and one piece may hold several events.
 * Lines other than `data:` are ignored. The server sends `\n` line ends only.
 */
export function createSseReader(): (text: string) => string[] {
  let buffer = '';
  return (text) => {
    buffer += text;
    const events: string[] = [];
    let end: number;
    while ((end = buffer.indexOf('\n\n')) !== -1) {
      const data = buffer.slice(0, end).split('\n')
        .filter(line => line.startsWith('data:'))
        .map(line => line.slice(line.startsWith('data: ') ? 6 : 5));
      buffer = buffer.slice(end + 2);
      if (data.length) events.push(data.join('\n'));
    }
    return events;
  };
}

export function createConnection({ apiUrl, sessionId, isActive, callbacks }: ConnectionOptions): Connection {
  const {
    onAnswer, onProgress, onSources, onToken, onStreamDropped,
    onStatus, onConnectedChange, onPendingReturned, onUnreadableMessage,
  } = callbacks;
  const setStatus = (text: string, ok = true): void => onStatus(text, ok);

  let token: string | null = null;
  let pending: OutgoingMessage | null = null;   // message sent but not yet answered
  let failures = 0;             // consecutive failed token requests
  let requesting = false;       // a token request is in flight
  let retryTimer: ReturnType<typeof setTimeout> | null = null;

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

  function retryLater(): void {
    setStatus(STATUS_RETRYING, false);
    const delay = Math.min(RETRY_BASE_MS * 2 ** failures, RETRY_MAX_MS);
    failures += 1;
    retryTimer = setTimeout(() => {
      retryTimer = null;
      void requestToken();
    }, delay);
  }

  // Only while someone is looking at the chat. A retry timer already running
  // is left alone, so reopening the panel never skips the backoff; a retry
  // that comes due while nobody is looking does nothing.
  function sync(): void {
    if (isActive() && token === null && !requesting && retryTimer === null && !unavailable) {
      void requestToken();
    }
  }

  async function requestToken(): Promise<void> {
    if (unavailable || !isActive()) return;
    requesting = true;
    setStatus(STATUS_CONNECTING);
    const first = firstAttempt;
    firstAttempt = false;
    try {
      token = await fetchToken();
    } catch (err) {
      requesting = false;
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
    requesting = false;
    failures = 0;
    onConnectedChange(true);
    setStatus(STATUS_CONNECTED);
  }

  // The server may already have answered a message whose stream failed, so it
  // is never resent (that could answer it twice). It goes back to the user.
  function returnPendingToUser(): void {
    if (!pending) return;
    const { query } = pending;
    pending = null;
    onPendingReturned(query);
  }

  // One event of the pending message's stream; true once it was the answer.
  function handleEvent(raw: string): boolean {
    let data: AnswerMessage | null;
    try {
      data = JSON.parse(raw);
    } catch {
      data = null;
    }
    if (data === null) {
      onUnreadableMessage();
      return false;
    }
    const type = typeof data === 'object' && 'type' in data ? data.type : undefined;
    if (type === 'status') {
      const stage = (data as { stage?: unknown }).stage;
      if (PROGRESS_STAGES.includes(stage)) onProgress(stage as ProgressStage);
      return false;
    }
    if (type === 'sources') {
      const citations = (data as { citations?: unknown }).citations;
      if (Array.isArray(citations)) onSources(citations.map(String));
      return false;
    }
    if (type === 'token') {
      const text = (data as { text?: unknown }).text;
      if (typeof text === 'string') onToken(text);
      return false;
    }
    // Any other typed event is unknown here and ignored; only `final` (or no
    // `type`) answers the pending message.
    if (type !== undefined && type !== 'final') return false;
    pending = null;
    failures = 0;
    setStatus(STATUS_CONNECTED);
    onAnswer(data);
    return true;
  }

  // Never cancelled because the panel closed or the tab was hidden: the answer
  // still arrives, is saved and sets the unread dot (J-7).
  async function stream(message: OutgoingMessage, bearer: string): Promise<void> {
    let events = 0;
    let answered = false;
    try {
      const resp = await fetch(`${apiUrl}/chat/stream`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${bearer}` },
        body: JSON.stringify({
          query: message.query,
          corpus_id: message.corpus_id,
          session_id: sessionId,
          transcript: message.transcript,
        }),
      });
      if (!resp.ok || !resp.body) throw new Error(`chat request failed (${resp.status})`);
      const reader = resp.body.getReader();
      const decoder = new TextDecoder();
      const read = createSseReader();
      for (;;) {
        const { done, value } = await reader.read();
        for (const data of read(done ? decoder.decode() : decoder.decode(value, { stream: true }))) {
          events += 1;
          if (handleEvent(data)) {
            answered = true;
            void reader.cancel().catch(() => {});  // nothing stays open after `final`
            return;
          }
        }
        if (done) break;
      }
    } catch {
      if (answered) return;  // the answer is in; a later failure changes nothing
    }
    // A non-200 reply, a network error, or a body that ended without `final`.
    if (events > 0) onStreamDropped();
    returnPendingToUser();
    setStatus(STATUS_ERROR, false);
  }

  function canSend(): boolean {
    return pending === null && token !== null && !unavailable;
  }

  function send(message: OutgoingMessage): boolean {
    if (!canSend() || token === null) return false;
    pending = message;
    void stream(message, token);
    return true;
  }

  return {
    send,
    canSend,
    hasPending: () => pending !== null,
    sync,
  };
}
