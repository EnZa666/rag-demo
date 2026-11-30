// ── Chat state: messages, input lock, corpus, status ─────────────────────────
// A hook over connection.ts (token, socket, backoff, 4401 resend, open only
// while needed), which stays a plain module the UI is called back from. This
// hook keeps what the components render and what sessionStorage holds in step.
//
// The text input is uncontrolled: what is in the box is the DOM value (read
// through inputRef), as before the React port. Callers and tests may set it
// directly and call form.requestSubmit().
import { useLayoutEffect, useRef, useState, type FormEvent, type RefObject } from 'react';
import { flushSync } from 'react-dom';
import {
  MAX_STORED_MESSAGES, loadSessionId, parseCorpus, parseMessages,
  type CorpusId, type Store, type StoredMessage,
} from './store';
import {
  STATUS_CONNECTING, createConnection, type AnswerMessage, type Connection, type ProgressStage,
} from './connection';

/** Thinking-bubble text for each progress step of a streamed turn. */
export const PROGRESS_TEXT: Record<ProgressStage, string> = {
  retrieving: 'Searching documents…',
  generating: 'Writing answer…',
};

/** A message on screen. Every one is also in the stored history until it is capped. */
export interface ChatMessage {
  id: number;
  role: 'user' | 'assistant';
  content: string;
  citations: string[];
  refusal: boolean;
  escalated: boolean;
}

/**
 * The answer being written (PER-54): its sources and the text so far. Only a
 * preview: never stored; the final answer replaces it.
 */
export interface StreamPreview {
  citations: string[];
  content: string;
}

// A list counts as "at the bottom" within this many pixels of it. Streaming
// auto-scroll and the "jump to latest" button (PER-56) share this test.
const BOTTOM_SLACK_PX = 40;

function isAtBottom(list: HTMLElement): boolean {
  return list.scrollHeight - list.scrollTop - list.clientHeight <= BOTTOM_SLACK_PX;
}

export interface ChatStatus {
  text: string;
  ok: boolean;
}

export interface UseChatOptions {
  apiUrl: string;
  store: Store;
  /** Whether anyone is looking at the chat (panel open, tab visible). */
  isActive(): boolean;
  /** An answer arrived (the panel uses it for the unread dot). */
  onAnswer(): void;
}

export interface Chat {
  messages: ChatMessage[];
  thinking: boolean;
  /** The latest progress step of the answer on its way, if the server sent one. */
  progress: ProgressStage | null;
  /** The answer being written, once its sources arrived; null otherwise. */
  stream: StreamPreview | null;
  startersHidden: boolean;
  corpus: CorpusId;
  status: ChatStatus;
  /** A socket is open: the input is writable. */
  connected: boolean;
  /** No answer is on its way: the input, Send and the corpus picker are usable. */
  inputEnabled: boolean;
  /** The input's value when the widget started (a question left unanswered). */
  initialInput: string;
  inputRef: RefObject<HTMLInputElement | null>;
  formRef: RefObject<HTMLFormElement | null>;
  messagesRef: RefObject<HTMLDivElement | null>;
  /** The message list is at (or near) its bottom, or does not overflow. */
  atBottom: boolean;
  /** Scroll the list to the newest message (the "jump to latest" button). */
  jumpToLatest(): void;
  submit(e: FormEvent<HTMLFormElement>): void;
  askStarter(question: string): void;
  switchCorpus(corpus: CorpusId): void;
  /** Bring the socket in line with isActive() (call on every change). */
  sync(): void;
}

interface Restored {
  sessionId: string;
  corpus: CorpusId;
  transcript: string;
  history: StoredMessage[];
  input: string;
}

// This tab's chat from sessionStorage. A question still unanswered when the
// last page unloaded never got its answer here, so (as after a dropped socket)
// it goes back into the input instead of being shown as sent.
function restore(store: Store): Restored {
  const sessionId = loadSessionId(store);
  const corpus = store.read('corpus', parseCorpus, 'customer_support' as CorpusId);
  let transcript = store.read('transcript', (raw: string) => raw, '');
  let history = store.read('messages', parseMessages, [] as StoredMessage[]);
  let input = '';
  const last = history[history.length - 1];
  if (last && last.role === 'user') {
    history = history.slice(0, -1);
    store.set('messages', JSON.stringify(history.slice(-MAX_STORED_MESSAGES)));
    const userLine = `User: ${last.content}\n`;
    if (transcript.endsWith(userLine)) {
      transcript = transcript.slice(0, -userLine.length);
      store.set('transcript', transcript);
    }
    input = last.content;
  }
  return { sessionId, corpus, transcript, history, input };
}

export function useChat({ apiUrl, store, isActive, onAnswer }: UseChatOptions): Chat {
  const [restored] = useState(() => restore(store));
  const nextId = useRef(0);
  const newId = (): number => nextId.current++;

  // Rendered again from data: answers go through DOMPurify like new ones.
  const [messages, setMessages] = useState<ChatMessage[]>(
    () => restored.history.map(m => ({ ...m, id: newId() })),
  );
  const [thinking, setThinking] = useState(false);
  const [progress, setProgress] = useState<ProgressStage | null>(null);
  const [stream, setStream] = useState<StreamPreview | null>(null);
  const [startersHidden, setStartersHidden] = useState(restored.history.length > 0);
  const [corpus, setCorpus] = useState<CorpusId>(restored.corpus);
  const [status, setStatusState] = useState<ChatStatus>({ text: STATUS_CONNECTING, ok: true });
  const [connected, setConnected] = useState(false);
  const [inputEnabled, setInputEnabled] = useState(true);

  // Not rendered, only stored and sent: plain refs.
  const transcript = useRef(restored.transcript);
  const history = useRef<StoredMessage[]>(restored.history);
  const inputRef = useRef<HTMLInputElement | null>(null);
  const formRef = useRef<HTMLFormElement | null>(null);
  const messagesRef = useRef<HTMLDivElement | null>(null);

  // The connection is created once; its callbacks read the latest options.
  const options = useRef({ isActive, onAnswer });
  options.current = { isActive, onAnswer };

  function saveTranscript(): void {
    store.set('transcript', transcript.current);
  }

  function saveHistory(): void {
    history.current = history.current.slice(-MAX_STORED_MESSAGES);
    store.set('messages', JSON.stringify(history.current));
  }

  function recordMessage(m: StoredMessage): void {
    history.current.push(m);
    saveHistory();
  }

  // ── The answer being written (PER-54) ─────────────────────────────────────
  // Tokens collect in streamText; the bubble shows them at most once per
  // animation frame. Stream updates keep the list scrolled to the bottom only
  // if it was there before the update (a reader who scrolled up stays put).
  const streamText = useRef('');
  // ── "Jump to latest" (PER-56) ──────────────────────────────────────────────
  // atBottom drives the button. A jump in progress (smooth scrolling) keeps
  // following new text until the list reaches the bottom or stops scrolling.
  const [atBottom, setAtBottom] = useState(true);
  const jumping = useRef(false);

  function checkBottom(): void {
    const list = messagesRef.current;
    if (!list) return;
    const bottom = isAtBottom(list);
    if (bottom) jumping.current = false;
    setAtBottom(bottom);
  }

  function scrollToEnd(list: HTMLElement): void {
    const reduce = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    list.scrollTo({ top: list.scrollHeight, behavior: reduce ? 'auto' : 'smooth' });
  }

  function jumpToLatest(): void {
    const list = messagesRef.current;
    if (!list) return;
    jumping.current = true;
    scrollToEnd(list);
  }

  // Scrolling by any means, and the list changing size (panel opened,
  // enlarged or shrunk), can move the list to or from the bottom.
  useLayoutEffect(() => {
    const list = messagesRef.current;
    if (!list) return;
    const onScrollEnd = (): void => { jumping.current = false; checkBottom(); };
    const resize = new ResizeObserver(checkBottom);
    list.addEventListener('scroll', checkBottom);
    list.addEventListener('scrollend', onScrollEnd);
    resize.observe(list);
    return () => {
      list.removeEventListener('scroll', checkBottom);
      list.removeEventListener('scrollend', onScrollEnd);
      resize.disconnect();
    };
  }, []);


  const streamCitations = useRef<string[] | null>(null);
  const frame = useRef<number | null>(null);

  function applyStream(): void {
    const list = messagesRef.current;
    const follow = list !== null && (isAtBottom(list) || jumping.current);
    const citations = streamCitations.current;
    flushSync(() => setStream(
      citations === null && !streamText.current
        ? null
        : { citations: citations ?? [], content: streamText.current },
    ));
    if (follow && list) {
      // A jump still on its way retargets to the new bottom.
      if (jumping.current) scrollToEnd(list);
      else list.scrollTop = list.scrollHeight;
    }
    checkBottom();
  }

  function cancelFrame(): void {
    if (frame.current !== null) cancelAnimationFrame(frame.current);
    frame.current = null;
  }

  function clearStream(): void {
    cancelFrame();
    streamText.current = '';
    streamCitations.current = null;
    setStream(null);
  }

  function show(m: Omit<ChatMessage, 'id'>): void {
    setMessages(list => [...list, { ...m, id: newId() }]);
  }

  // Socket events update the DOM within the event's own task, as the widget
  // did before React (the answer is on screen when onmessage returns).
  const now = <A extends unknown[]>(fn: (...args: A) => void) =>
    (...args: A): void => flushSync(() => fn(...args));

  const connection = useRef<Connection | null>(null);
  if (connection.current === null) {
    connection.current = createConnection({
      apiUrl,
      sessionId: restored.sessionId,
      isActive: () => options.current.isActive(),
      callbacks: {
        onStatus: (text, ok) => setStatusState({ text, ok }),
        onConnectedChange: setConnected,
        onUnreadableMessage: now(() => setThinking(false)),
        onProgress: now((stage: ProgressStage) => setProgress(stage)),
        onSources: (citations: string[]) => {
          streamCitations.current = citations;
          cancelFrame();
          applyStream();
        },
        onToken: (text: string) => {
          streamText.current += text;
          if (frame.current === null) {
            frame.current = requestAnimationFrame(() => {
              frame.current = null;
              applyStream();
            });
          }
        },
        // The partial bubble goes; the turn restarts at "Thinking" (resent
        // after 4401) or ends with the question back in the input.
        onStreamDropped: now(() => {
          clearStream();
          setProgress(null);
        }),

        // The socket closed after carrying the question, and the server may
        // already have answered it, so it was not resent. It goes back into the
        // input box for the user to send again.
        onPendingReturned: now((query: string) => {
          const userLine = `User: ${query}\n`;
          if (transcript.current.endsWith(userLine)) {
            transcript.current = transcript.current.slice(0, -userLine.length);
            saveTranscript();
          }
          const input = inputRef.current;
          if (input && !input.value) input.value = query;
          setThinking(false);
          setProgress(null);
          setInputEnabled(true);
        }),

        onAnswer: now((data: AnswerMessage) => {
          clearStream();
          setThinking(false);
          setProgress(null);
          const citations = Array.isArray(data.citations) ? data.citations.map(String) : [];
          const content = String(data.answer || '');
          // Shown with the server's truthiness, stored as strict booleans (as before).
          show({
            role: 'assistant', content, citations,
            refusal: !!data.refusal, escalated: !!data.escalated,
          });
          recordMessage({
            role: 'assistant', content, citations,
            refusal: data.refusal === true, escalated: data.escalated === true,
          });
          if (data.answer) {
            transcript.current += `Assistant: ${String(data.answer)}\n`;
            saveTranscript();
          }
          options.current.onAnswer();
          setInputEnabled(true);
        }),
      },
    });
  }
  const conn = connection.current;

  // Keep the newest message in view. Not on first render: restored messages
  // were never scrolled to (they are added while the panel is hidden).
  const rendered = useRef(false);
  useLayoutEffect(() => {
    if (!rendered.current) { rendered.current = true; return; }
    const list = messagesRef.current;
    if (list) list.scrollTop = list.scrollHeight;
    checkBottom();
  }, [messages, thinking]);

  function submit(e: FormEvent<HTMLFormElement>): void {
    e.preventDefault();
    const input = inputRef.current;
    if (!input) return;
    const query = input.value.trim();
    if (!query || !conn.canSend()) return;

    setStartersHidden(true);
    show({ role: 'user', content: query, citations: [], refusal: false, escalated: false });
    recordMessage({ role: 'user', content: query, citations: [], refusal: false, escalated: false });
    setThinking(true);
    setProgress(null);
    setInputEnabled(false);

    transcript.current += `User: ${query}\n`;
    saveTranscript();
    conn.send({ query, corpus_id: corpus, transcript: transcript.current, stream: true });
    input.value = '';
  }

  function askStarter(question: string): void {
    const input = inputRef.current;
    if (!input) return;
    input.value = question;
    formRef.current?.requestSubmit();
  }

  // Switching corpus starts a new conversation: messages and transcript go.
  function switchCorpus(next: CorpusId): void {
    if (next === corpus || conn.hasPending()) return;
    setCorpus(next);
    store.set('corpus', next);
    transcript.current = '';
    saveTranscript();
    history.current = [];
    saveHistory();
    setThinking(false);
    setProgress(null);
    setMessages([]);
    setStartersHidden(false);
  }

  return {
    messages, thinking, progress, stream, startersHidden, corpus, status, connected, inputEnabled,
    initialInput: restored.input,
    inputRef, formRef, messagesRef, atBottom, jumpToLatest,
    submit, askStarter, switchCorpus,
    sync: conn.sync,
  };
}
