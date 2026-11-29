// ── State in sessionStorage (PER-19) ─────────────────────────────────────────
// Keys are namespaced `rag_widget.*` on the host page's origin and last for the
// browser tab. Every value is checked on read; one that is corrupt or not
// allowed is removed and its default used. Nothing rendered is ever stored:
// messages are kept as data and rendered (and sanitised) again on restore.
// If storage is blocked (e.g. sandboxed iframes), state lives in memory only.
// No DOM code here (PER-49): the UI reads and writes through this module.

export const CORPORA = [
  ['customer_support', 'Customer Support'],
  ['hr_portal', 'HR Portal'],
  ['internal_it', 'Internal IT'],
] as const;
export type CorpusId = (typeof CORPORA)[number][0];

export const STATES = ['closed', 'compact', 'large'] as const;
export type PanelState = (typeof STATES)[number];

export const MAX_STORED_MESSAGES = 50;
const UUID_RE = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

export interface StoredMessage {
  role: 'user' | 'assistant';
  content: string;
  citations: string[];
  refusal: boolean;
  escalated: boolean;
}

/** Returns the value, or undefined when the stored text is not valid. */
export type Parser<T> = (raw: string) => T | undefined;

export interface Store {
  get(key: string): string | null;
  set(key: string, value: string): void;
  remove(key: string): void;
  read<T, F>(key: string, parse: Parser<T>, fallback: F): T | F;
}

export function createStore(): Store {
  const PREFIX = 'rag_widget.';
  let storage: Storage | null = null;
  try {
    storage = window.sessionStorage;
    storage.getItem(PREFIX + 'probe');
  } catch {
    storage = null;
  }
  const memory = new Map<string, string>();

  const store: Store = {
    get(key) {
      try {
        return storage ? storage.getItem(PREFIX + key) : (memory.get(key) ?? null);
      } catch {
        return null;
      }
    },
    set(key, value) {
      try {
        if (storage) storage.setItem(PREFIX + key, value);
        else memory.set(key, value);
      } catch { /* quota exceeded or blocked: keep going without saving */ }
    },
    remove(key) {
      try {
        if (storage) storage.removeItem(PREFIX + key);
        else memory.delete(key);
      } catch { /* ignore */ }
    },
    read(key, parse, fallback) {
      const raw = store.get(key);
      if (raw === null) return fallback;
      let value;
      try { value = parse(raw); } catch { value = undefined; }
      if (value === undefined) {
        store.remove(key);
        return fallback;
      }
      return value;
    },
  };
  return store;
}

export function parseState(raw: string): PanelState | undefined {
  return (STATES as readonly string[]).includes(raw) ? (raw as PanelState) : undefined;
}

export function parseCorpus(raw: string): CorpusId | undefined {
  return CORPORA.some(([id]) => id === raw) ? (raw as CorpusId) : undefined;
}

export function parseBool(raw: string): boolean | undefined {
  return raw === 'true' ? true : raw === 'false' ? false : undefined;
}

export function parseSessionId(raw: string): string | undefined {
  return UUID_RE.test(raw) ? raw : undefined;
}

// A JSON list of {role, content, citations, refusal, escalated}. Items that do
// not have that shape are dropped; anything but a list discards the key.
export function parseMessages(raw: string): StoredMessage[] | undefined {
  const list: unknown = JSON.parse(raw);
  if (!Array.isArray(list)) return undefined;
  return list
    .filter((m): m is Record<string, unknown> & StoredMessage =>
      !!m && (m.role === 'user' || m.role === 'assistant') && typeof m.content === 'string')
    .map((m): StoredMessage => ({
      role: m.role,
      content: m.content,
      citations: Array.isArray(m.citations)
        ? (m.citations as unknown[]).filter((c): c is string => typeof c === 'string')
        : [],
      refusal: m.refusal === true,
      escalated: m.escalated === true,
    }))
    .slice(-MAX_STORED_MESSAGES);
}

/** This tab's chat session id: the stored one if valid, else a new one (saved). */
export function loadSessionId(store: Store): string {
  let sessionId = store.read('session_id', parseSessionId, null);
  if (!sessionId) {
    sessionId = crypto.randomUUID();
    store.set('session_id', sessionId);
  }
  return sessionId;
}
