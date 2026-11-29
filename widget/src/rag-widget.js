// Embeddable chat widget (PER-14). Load it on any page with:
//
//   <script type="module" src="/widget/rag-widget.js" data-rag-widget></script>
//
// Optional settings on the same tag (PER-18): data-api-url, data-position
// (bottom-right | bottom-left), data-offset (0-200 px), data-title,
// data-primary-color (#rgb | #rrggbb), data-greeting, data-slack-join-url.
// Invalid values fall back to the default with one console warning each.
//
// It renders a launcher button into an open shadow root on #rag-widget-root,
// so host page CSS cannot reach the widget and widget CSS cannot reach the
// page. A closed widget makes no API calls: it connects on first open.
// See docs/floating-widget/spec.md.

import { marked } from 'marked';
import DOMPurify from 'dompurify';

const ROOT_ID = 'rag-widget-root';
// Constant SVG markup for the launcher, never user data.
const CHAT_ICON =
  '<svg viewBox="0 0 24 24" width="26" height="26" aria-hidden="true" focusable="false">' +
  '<path fill="currentColor" d="M4 4h16a2 2 0 0 1 2 2v10a2 2 0 0 1-2 2H8l-4 4V6a2 2 0 0 1 2-2z"/>' +
  '</svg>';
// Header icons (constant markup): enlarge, shrink and minimise.
const ENLARGE_ICON = svgIcon('M4 10V4h6M20 14v6h-6M4 4l6 6M20 20l-6-6');
const SHRINK_ICON = svgIcon('M10 4v6H4M14 20v-6h6M4 4l6 6M20 20l-6-6');
const MINIMISE_ICON = svgIcon('M5 12h14');
const DEFAULTS = {
  position: 'bottom-right',
  offset: 20,
  title: 'Support',
  primaryColor: '#1a1a2e',
};
const CORPORA = [
  ['customer_support', 'Customer Support'],
  ['hr_portal', 'HR Portal'],
  ['internal_it', 'Internal IT'],
];
const STATES = ['closed', 'compact', 'large'];
const MAX_STORED_MESSAGES = 50;
const UUID_RE = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

const DEFAULT_GREETING =
  "Hello! I'm the Meridian Labs support assistant. Ask me anything about our " +
  "products, HR policies, or IT processes — I'll answer from our official documents " +
  'and show you exactly where the answer came from.';

// Module scripts have no document.currentScript, so the tag is found by its
// marker attribute. Only one widget per page: the first tag wins.
const scriptTags = document.querySelectorAll('script[data-rag-widget]');
const scriptTag = scriptTags[0];

if (!scriptTag) {
  console.warn('rag-widget: no <script data-rag-widget> tag found; widget not started.');
} else {
  warnExtraTags(scriptTags);
  // A second tag with a different src loads this module again; it finds the
  // widget already there and stops (warnExtraTags has already said why).
  if (!document.getElementById(ROOT_ID)) {
    const begin = () => start(readSettings(scriptTag));
    if (document.body) begin();
    else document.addEventListener('DOMContentLoaded', begin, { once: true });
  }
}

function warnExtraTags(tags) {
  const extras = [...tags].slice(1).filter(t => !t.hasAttribute('data-rag-widget-ignored'));
  if (extras.length === 0) return;
  extras.forEach(t => t.setAttribute('data-rag-widget-ignored', ''));
  console.warn(
    `rag-widget: only one widget per page; ignoring ${extras.length} extra ` +
    '<script data-rag-widget> tag(s).',
  );
}

// ── State in sessionStorage (PER-19) ─────────────────────────────────────────
// Keys are namespaced `rag_widget.*` on the host page's origin and last for the
// browser tab. Every value is checked on read; one that is corrupt or not
// allowed is removed and its default used. Nothing rendered is ever stored:
// messages are kept as data and rendered (and sanitised) again on restore.
// If storage is blocked (e.g. sandboxed iframes), state lives in memory only.
function createStore() {
  const PREFIX = 'rag_widget.';
  let storage = null;
  try {
    storage = window.sessionStorage;
    storage.getItem(PREFIX + 'probe');
  } catch {
    storage = null;
  }
  const memory = new Map();

  const store = {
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
    // `parse` returns the value, or undefined when the stored text is not valid.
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

// Function declarations (hoisted): start() runs before this part of the module.
function parseState(raw) { return STATES.includes(raw) ? raw : undefined; }
function parseCorpus(raw) { return CORPORA.some(([id]) => id === raw) ? raw : undefined; }
function parseBool(raw) { return raw === 'true' ? true : raw === 'false' ? false : undefined; }
function parseSessionId(raw) { return UUID_RE.test(raw) ? raw : undefined; }

// A JSON list of {role, content, citations, refusal, escalated}. Items that do
// not have that shape are dropped; anything but a list discards the key.
function parseMessages(raw) {
  const list = JSON.parse(raw);
  if (!Array.isArray(list)) return undefined;
  return list
    .filter(m => m && (m.role === 'user' || m.role === 'assistant') &&
                 typeof m.content === 'string')
    .map(m => ({
      role: m.role,
      content: m.content,
      citations: Array.isArray(m.citations) ? m.citations.filter(c => typeof c === 'string') : [],
      refusal: m.refusal === true,
      escalated: m.escalated === true,
    }))
    .slice(-MAX_STORED_MESSAGES);
}

// ── Settings from data-* attributes ──────────────────────────────────────────
// Every value is checked; a bad one falls back to its default with exactly one
// console warning. Title and greeting are only ever used as text.
function readSettings(tag) {
  const warn = (name, value, rule) =>
    console.warn(`rag-widget: ignoring data-${name}="${value}" (${rule}); using the default.`);
  const attr = name => tag.getAttribute(`data-${name}`);

  let apiUrl = location.origin;
  const rawApi = attr('api-url');
  if (rawApi !== null) {
    let url = null;
    try { url = new URL(rawApi.trim()); } catch { /* relative or malformed */ }
    if (url && /^https?:$/.test(url.protocol) && !url.search && !url.hash &&
        !url.username && !url.password) {
      apiUrl = (url.origin + url.pathname).replace(/\/+$/, '');
    } else {
      warn('api-url', rawApi, 'must be an absolute http(s) URL without query or fragment');
    }
  }

  let position = DEFAULTS.position;
  const rawPosition = attr('position');
  if (rawPosition !== null) {
    if (rawPosition === 'bottom-right' || rawPosition === 'bottom-left') position = rawPosition;
    else warn('position', rawPosition, 'must be bottom-right or bottom-left');
  }

  let offset = DEFAULTS.offset;
  const rawOffset = attr('offset');
  if (rawOffset !== null) {
    const n = /^\d{1,3}$/.test(rawOffset.trim()) ? Number(rawOffset.trim()) : NaN;
    if (n >= 0 && n <= 200) offset = n;
    else warn('offset', rawOffset, 'must be a whole number of pixels from 0 to 200');
  }

  let primaryColor = DEFAULTS.primaryColor;
  const rawColor = attr('primary-color');
  if (rawColor !== null) {
    if (/^#(?:[0-9a-f]{3}|[0-9a-f]{6})$/i.test(rawColor.trim())) primaryColor = rawColor.trim();
    else warn('primary-color', rawColor, 'must be #rgb or #rrggbb');
  }

  const text = (name, fallback) => {
    const raw = attr(name);
    if (raw === null) return fallback;
    if (raw.trim()) return raw.trim();
    warn(name, raw, 'must not be empty');
    return fallback;
  };

  let slackJoinUrl = null;
  const rawSlack = attr('slack-join-url');
  if (rawSlack !== null) {
    let url = null;
    try { url = new URL(rawSlack.trim()); } catch { /* malformed */ }
    if (url && url.protocol === 'https:') slackJoinUrl = url.href;
    else warn('slack-join-url', rawSlack, 'must be an https URL');
  }

  return {
    apiUrl,
    position,
    offset,
    primaryColor,
    title: text('title', DEFAULTS.title),
    greeting: text('greeting', DEFAULT_GREETING),
    slackJoinUrl,
  };
}

function start(settings) {
  const { apiUrl, position, offset, primaryColor, title, slackJoinUrl } = settings;
  const greetingText = settings.greeting;

  // ── Host element and shadow root ─────────────────────────────────────────
  const host = document.createElement('div');
  host.id = ROOT_ID;
  // Inline !important so host page rules (even !important ones on `*` or
  // `div`) cannot move or hide the widget. The corner and offset go in as
  // custom properties: `all: initial` in :host resets right/left/bottom, so
  // :host reads them back from these variables (see rag-widget.css).
  const left = position === 'bottom-left';
  for (const [prop, value] of [
    ['all', 'initial'],
    ['position', 'fixed'],
    ['z-index', '2147483000'],
    ['display', 'block'],
    ['--rw-bottom', `${offset}px`],
    ['--rw-right', left ? 'auto' : `${offset}px`],
    ['--rw-left', left ? `${offset}px` : 'auto'],
  ]) {
    host.style.setProperty(prop, value, 'important');
  }
  const shadow = host.attachShadow({ mode: 'open' });

  const css = document.createElement('link');
  css.rel = 'stylesheet';
  // @vite-ignore keeps this a runtime URL next to the served bundle; without it
  // Vite would inline the stylesheet as a data: URL, which strict CSPs block.
  css.href = new URL(/* @vite-ignore */ './rag-widget.css', import.meta.url).href;
  shadow.appendChild(css);

  const root = el('div', 'rw');
  root.dataset.position = position;
  root.style.setProperty('--offset', `${offset}px`);
  root.style.setProperty('--primary', primaryColor);
  shadow.appendChild(root);

  // ── Panel ────────────────────────────────────────────────────────────────
  const panel = el('div', 'panel');
  panel.id = 'rw-panel';
  panel.hidden = true;
  panel.setAttribute('role', 'dialog');
  panel.setAttribute('aria-label', title);

  const header = el('header', 'header');
  const headerTop = el('div', 'header-top');
  const titleEl = el('span', 'title');
  titleEl.textContent = title;
  const statusEl = el('span', 'status');
  statusEl.setAttribute('role', 'status');
  statusEl.textContent = 'Connecting…';
  // Enlarge/shrink is one button whose label and icon follow the state.
  const sizeBtn = el('button', 'icon-btn size-btn');
  sizeBtn.type = 'button';
  const minimiseBtn = el('button', 'icon-btn minimise-btn');
  minimiseBtn.type = 'button';
  minimiseBtn.setAttribute('aria-label', 'Minimise chat');
  minimiseBtn.title = 'Minimise';
  minimiseBtn.innerHTML = MINIMISE_ICON;
  const headerActions = el('div', 'header-actions');
  headerActions.append(statusEl, sizeBtn, minimiseBtn);
  headerTop.append(titleEl, headerActions);

  const switcher = el('div', 'corpus-switcher');
  const corpusBtns = CORPORA.map(([id, label]) => {
    const b = el('button', 'corpus-btn');
    b.type = 'button';
    b.dataset.corpus = id;
    b.textContent = label;
    switcher.appendChild(b);
    return b;
  });
  header.append(headerTop, switcher);

  const messages = el('div', 'messages');
  messages.setAttribute('aria-live', 'polite');
  messages.setAttribute('aria-label', 'Chat messages');

  const greeting = el('div', 'message assistant');
  const greetingBubble = el('div', 'bubble');
  greetingBubble.textContent = greetingText;
  greeting.appendChild(greetingBubble);

  const starterSection = el('div', 'starter-questions');
  const starterLabel = el('p', 'starter-label');
  starterLabel.textContent = 'Try asking:';
  const starterChips = el('div', 'starter-chips');
  starterSection.append(starterLabel, starterChips);
  messages.append(greeting, starterSection);

  const footer = el('footer', 'input-area');
  const form = el('form', 'input-form');
  form.autocomplete = 'off';
  const input = el('input', 'text-input');
  input.type = 'text';
  input.placeholder = 'Ask a question…';
  input.maxLength = 500;
  input.setAttribute('aria-label', 'Your question');
  const sendBtn = el('button', 'send-btn');
  sendBtn.type = 'submit';
  sendBtn.textContent = 'Send';
  sendBtn.setAttribute('aria-label', 'Send');
  form.append(input, sendBtn);
  footer.appendChild(form);

  if (slackJoinUrl) {
    const note = el('p', 'footer-note');
    note.append('Watch escalations arrive in real time → ');
    const link = el('a');
    link.href = slackJoinUrl;
    link.target = '_blank';
    link.rel = 'noopener';
    link.textContent = 'Join demo Slack workspace';
    note.appendChild(link);
    footer.appendChild(note);
  }

  panel.append(header, messages, footer);

  // ── Launcher ─────────────────────────────────────────────────────────────
  const launcher = el('button', 'launcher');
  launcher.type = 'button';
  launcher.setAttribute('aria-label', 'Open chat');
  launcher.setAttribute('aria-expanded', 'false');
  launcher.setAttribute('aria-controls', panel.id);
  launcher.innerHTML = CHAT_ICON;  // constant SVG markup, never user data
  const unreadDot = el('span', 'unread-dot');
  unreadDot.hidden = true;
  launcher.appendChild(unreadDot);

  root.append(panel, launcher);
  document.body.appendChild(host);

  // ── Panel state ──────────────────────────────────────────────────────────
  // One of 'closed', 'compact' or 'large'. Every change goes through
  // setState(), which also saves it for the next page in this tab. Sizes live
  // in the CSS, keyed on data-state; below 640 px an open panel fills the
  // screen. The chat socket is open only while the panel is open and the tab
  // is visible (PER-21); see chat.sync().
  const store = createStore();
  let state = 'closed';
  let unread = false;

  // The unread dot: an answer arrived while the panel was closed.
  function setUnread(value) {
    unread = value;
    store.set('unread', String(value));
    unreadDot.hidden = !value;
    launcher.setAttribute('aria-label', value ? 'Open chat (new reply)' : 'Open chat');
  }

  // `restoring` is set only for the state restored on page load: it must not
  // move focus away from wherever the host page put it.
  function setState(next, { restoring = false } = {}) {
    const prev = state;
    state = next;
    store.set('state', next);
    const open = next !== 'closed';
    if (open && unread) setUnread(false);
    root.dataset.state = next;
    panel.hidden = !open;
    launcher.setAttribute('aria-expanded', String(open));
    const large = next === 'large';
    sizeBtn.setAttribute('aria-label', large ? 'Shrink chat' : 'Enlarge chat');
    sizeBtn.title = large ? 'Shrink' : 'Enlarge';
    sizeBtn.innerHTML = large ? SHRINK_ICON : ENLARGE_ICON;

    chat.sync();
    if (restoring) return;
    if (open && prev === 'closed') input.focus();
    if (!open && prev !== 'closed') launcher.focus();
  }

  launcher.addEventListener('click', () => setState(state === 'closed' ? 'compact' : 'closed'));
  sizeBtn.addEventListener('click', () => setState(state === 'large' ? 'compact' : 'large'));
  minimiseBtn.addEventListener('click', () => setState('closed'));

  // Esc steps down one level: large → compact → closed. Only keys pressed
  // inside the widget count; the host page keeps its own Esc.
  root.addEventListener('keydown', (e) => {
    if (e.key !== 'Escape' || state === 'closed') return;
    e.preventDefault();
    setState(state === 'large' ? 'compact' : 'closed');
  });

  const chat = createChat({
    apiUrl, messages, form, input, sendBtn, statusEl, corpusBtns, starterSection, starterChips,
    store,
    onAnswer: () => { if (state === 'closed') setUnread(true); },
    // Whether anyone is looking at the chat. Only then is a socket kept open:
    // on Cloud Run an open socket is an open, billed request.
    isActive: () => state !== 'closed' && document.visibilityState !== 'hidden',
  });

  document.addEventListener('visibilitychange', () => chat.sync());

  // Restore this tab's panel state; an open panel connects right away.
  setUnread(store.read('unread', parseBool, false));
  setState(store.read('state', parseState, 'closed'), { restoring: true });
}

// ── Chat: token, WebSocket and messages ──────────────────────────────────────
// The connection rules below (PER-11: token per connect, resend once after
// 4401, backoff) are covered by tests/widget_browser/test_widget_reconnect.py.
function createChat({
  apiUrl, messages, form, input, sendBtn, statusEl, corpusBtns, starterSection, starterChips,
  store, onAnswer, isActive,
}) {
  // ── State (restored from this tab's sessionStorage) ──────────────────────
  let sessionId = store.read('session_id', parseSessionId, null);
  if (!sessionId) {
    sessionId = crypto.randomUUID();
    store.set('session_id', sessionId);
  }

  let activeCorpus = store.read('corpus', parseCorpus, 'customer_support');
  let ws = null;
  let transcript = store.read('transcript', raw => raw, '');
  let history = store.read('messages', parseMessages, []);
  let thinking = null;

  function saveTranscript() {
    store.set('transcript', transcript);
  }

  function saveHistory() {
    history = history.slice(-MAX_STORED_MESSAGES);
    store.set('messages', JSON.stringify(history));
  }

  function recordMessage(role, content, opts = {}) {
    history.push({
      role,
      content,
      citations: Array.isArray(opts.citations) ? opts.citations.map(String) : [],
      refusal: opts.refusal === true,
      escalated: opts.escalated === true,
    });
    saveHistory();
  }

  // ── Connection state ─────────────────────────────────────────────────────
  // Every connect() first asks POST /auth/session for a token (10 per minute
  // per IP), so failed connects back off: 3 s, 6 s, 12 s … up to 60 s. That
  // keeps a reconnect loop against a down or rejecting server to about five
  // token requests in its first minute, and fewer after that.
  const RETRY_BASE_MS = 3000;
  const RETRY_MAX_MS = 60000;
  const STABLE_MS = 60000;      // a socket open this long resets the backoff
  const CLOSE_TOKEN_EXPIRED = 4401;

  let pending = null;           // message sent but not yet answered
  let failures = 0;             // consecutive connections that ended badly
  let expiredResends = 0;       // 4401 closes since the last answer
  let reconnectTimer = null;

  // ── Reachability (PER-18) ────────────────────────────────────────────────
  const STATUS_CONNECTING = 'Connecting…';
  const STATUS_RETRYING = 'Can\u2019t reach support — retrying…';
  const STATUS_UNAVAILABLE = 'Chat is unavailable on this site.';
  // A token request blocked by CORS looks like any network error. So when the
  // API is on another origin and the very first token request fails that way,
  // the site is taken to be not allowed: show J-8 and stop retrying.
  const crossOrigin = new URL(apiUrl).origin !== location.origin;
  let firstAttempt = true;
  let unavailable = false;

  // The input is usable only while a socket is open. It is made read-only and
  // aria-disabled (not `disabled`) so it can still take focus when the panel
  // opens; Send is disabled. `inputEnabled` is the separate "waiting for an
  // answer" lock.
  let connected = false;
  let inputEnabled = true;

  function syncInput() {
    input.disabled = !inputEnabled;
    input.readOnly = !connected;
    input.setAttribute('aria-disabled', String(!connected || !inputEnabled));
    sendBtn.disabled = !connected || !inputEnabled;
    // No corpus switch while an answer is on its way: it belongs to the
    // current conversation, which a switch would clear.
    corpusBtns.forEach(b => { b.disabled = !inputEnabled; });
  }

  function setConnected(value) {
    connected = value;
    syncInput();
  }

  // ── Starter questions per corpus ─────────────────────────────────────────
  const STARTERS = {
    customer_support: [
      'What is the refund policy for annual subscriptions?',
      'What uptime guarantee does the SLA offer?',
      'How do I reset my account password?',
    ],
    hr_portal: [
      'How does the performance review cycle work?',
      'What health insurance options are available?',
      'How do I request parental leave?',
    ],
    internal_it: [
      'How do I connect to the corporate VPN?',
      'How do I set up multi-factor authentication?',
      'How do I report a security incident?',
    ],
  };

  function renderStarters(corpus) {
    starterChips.replaceChildren();
    (STARTERS[corpus] || []).forEach(q => {
      const chip = el('button', 'starter-chip');
      chip.type = 'button';
      chip.textContent = q;
      chip.addEventListener('click', () => {
        input.value = q;
        form.requestSubmit();
      });
      starterChips.appendChild(chip);
    });
  }

  function hideStarters() {
    starterSection.hidden = true;
  }

  renderStarters(activeCorpus);
  corpusBtns.forEach(b => b.classList.toggle('active', b.dataset.corpus === activeCorpus));

  // ── Helpers ───────────────────────────────────────────────────────────────
  function setStatus(text, ok = true) {
    statusEl.textContent = text;
    statusEl.classList.toggle('error', !ok);
  }

  function scrollBottom() {
    messages.scrollTop = messages.scrollHeight;
  }

  function appendMessage(role, content, opts = {}) {
    const wrap = el('div', `message ${role}`);
    const bubble = el('div', 'bubble');
    if (opts.refusal) bubble.classList.add('refusal');
    if (opts.escalated) bubble.classList.add('escalated');
    if (role === 'assistant' && content) {
      // The only innerHTML of untrusted data: the widget runs on the client's
      // origin, so every answer goes through DOMPurify.
      bubble.innerHTML = DOMPurify.sanitize(marked.parse(String(content)));
    } else {
      bubble.textContent = content;
    }
    wrap.appendChild(bubble);

    if (Array.isArray(opts.citations) && opts.citations.length > 0) {
      const chips = el('div', 'citations');
      opts.citations.forEach(c => {
        const chip = el('span', 'citation-chip');
        chip.textContent = String(c);
        chip.title = String(c);
        chips.appendChild(chip);
      });
      wrap.appendChild(chips);
    }

    messages.appendChild(wrap);
    scrollBottom();
    return wrap;
  }

  function showThinking() {
    thinking = el('div', 'message assistant');
    const b = el('div', 'bubble thinking');
    b.textContent = 'Thinking';
    thinking.appendChild(b);
    messages.appendChild(thinking);
    scrollBottom();
  }

  function hideThinking() {
    if (thinking) { thinking.remove(); thinking = null; }
  }

  function setInputEnabled(enabled) {
    inputEnabled = enabled;
    syncInput();
  }

  syncInput();

  // ── Restore the conversation ─────────────────────────────────────────────
  // A question still unanswered when the last page unloaded never got its
  // answer here, so (as after a dropped socket) it goes back into the input
  // instead of being shown as sent.
  const last = history[history.length - 1];
  if (last && last.role === 'user') {
    history.pop();
    saveHistory();
    const userLine = `User: ${last.content}\n`;
    if (transcript.endsWith(userLine)) {
      transcript = transcript.slice(0, -userLine.length);
      saveTranscript();
    }
    input.value = last.content;
  }
  // Rendered again from data: answers go through DOMPurify like new ones.
  history.forEach(m => appendMessage(m.role, m.content, m));
  if (history.length > 0) hideStarters();

  // ── Corpus switcher ───────────────────────────────────────────────────────
  // Switching corpus starts a new conversation: messages and transcript go.
  corpusBtns.forEach(btn => {
    btn.addEventListener('click', () => {
      if (btn.dataset.corpus === activeCorpus || pending) return;
      corpusBtns.forEach(b => b.classList.remove('active'));
      btn.classList.add('active');
      activeCorpus = btn.dataset.corpus;
      store.set('corpus', activeCorpus);
      transcript = '';
      saveTranscript();
      history = [];
      saveHistory();
      hideThinking();
      [...messages.querySelectorAll('.message')].slice(1).forEach(m => m.remove());  // keep greeting
      renderStarters(activeCorpus);
      starterSection.hidden = false;
    });
  });

  // ── WebSocket ─────────────────────────────────────────────────────────────
  async function fetchToken() {
    const resp = await fetch(`${apiUrl}/auth/session`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ session_id: sessionId }),
    });
    if (!resp.ok) throw new Error(`token request failed (${resp.status})`);
    return (await resp.json()).token;
  }

  function scheduleConnect(delayMs) {
    if (reconnectTimer !== null) return;  // never run two reconnects at once
    reconnectTimer = setTimeout(() => {
      reconnectTimer = null;
      connect();
    }, delayMs);
  }

  function retryLater() {
    setStatus(STATUS_RETRYING, false);
    const delay = Math.min(RETRY_BASE_MS * 2 ** failures, RETRY_MAX_MS);
    failures += 1;
    scheduleConnect(delay);
  }

  // After a close other than 4401 the server may already have answered the
  // pending message, so it is not resent (that could answer it twice). It goes
  // back into the input box for the user to send again.
  function returnPendingToUser() {
    const userLine = `User: ${pending.query}\n`;
    if (transcript.endsWith(userLine)) {
      transcript = transcript.slice(0, -userLine.length);
      saveTranscript();
    }
    if (!input.value) input.value = pending.query;
    pending = null;
    hideThinking();
    setInputEnabled(true);
  }

  // ── Open only while needed (PER-21) ──────────────────────────────────────
  // A socket is wanted while the chat is active (panel open, tab visible), or
  // while an answer is still on its way: that answer must arrive (and set the
  // unread dot if the panel is closed) before the socket goes.
  let connecting = false;       // a token request is in flight

  function wanted() {
    return isActive() || pending !== null;
  }

  // Bring the connection in line with wanted(). A close made here is not a
  // failure: the socket is detached first, so its onclose does nothing (no
  // retry, no backoff, no question handed back, no "retrying" status).
  // A reconnect timer already running is left alone, so reopening the panel
  // never skips the backoff; it stops by itself if nobody wants it then.
  function sync() {
    if (wanted()) {
      if (!ws && !connecting && reconnectTimer === null && !unavailable) connect();
      return;
    }
    if (ws) {
      const sock = ws;
      ws = null;
      setConnected(false);
      setStatus(STATUS_CONNECTING);  // shown again when the panel reopens
      sock.close(1000);
    }
  }

  async function connect() {
    if (unavailable || !wanted()) return;
    connecting = true;
    setStatus(STATUS_CONNECTING);
    const first = firstAttempt;
    firstAttempt = false;
    let token;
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
    let openedAt = null;

    sock.onopen = () => {
      if (sock !== ws) return;
      openedAt = Date.now();
      setConnected(true);
      setStatus('Connected');
      // A message is only still pending here after a 4401 close (the server
      // did not process it), possibly followed by connects that never opened,
      // so sending it again cannot answer it twice.
      if (pending) sock.send(JSON.stringify(pending));
    };

    sock.onclose = (evt) => {
      if (sock !== ws) return;
      ws = null;
      setConnected(false);
      if (openedAt !== null && Date.now() - openedAt >= STABLE_MS) failures = 0;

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
      if (sock === ws) setStatus('Connection error', false);
    };

    sock.onmessage = (evt) => {
      if (sock !== ws) return;
      hideThinking();
      let data;
      try {
        data = JSON.parse(evt.data);
      } catch {
        return;
      }
      const opts = {
        citations: Array.isArray(data.citations) ? data.citations : [],
        refusal: data.refusal,
        escalated: data.escalated,
      };
      appendMessage('assistant', data.answer || '', opts);
      recordMessage('assistant', String(data.answer || ''), opts);
      if (data.answer) {
        transcript += `Assistant: ${data.answer}\n`;
        saveTranscript();
      }
      onAnswer();
      pending = null;
      failures = 0;
      expiredResends = 0;
      setInputEnabled(true);
      sync();  // the answer was the last reason to keep a hidden chat open
    };
  }

  // ── Send ─────────────────────────────────────────────────────────────────
  form.addEventListener('submit', (e) => {
    e.preventDefault();
    const query = input.value.trim();
    if (!query || pending || !ws || ws.readyState !== WebSocket.OPEN) return;

    hideStarters();
    appendMessage('user', query);
    recordMessage('user', query);
    showThinking();
    setInputEnabled(false);

    transcript += `User: ${query}\n`;
    saveTranscript();
    pending = { query, corpus_id: activeCorpus, transcript };
    ws.send(JSON.stringify(pending));
    input.value = '';
  });

  return { sync };
}

function svgIcon(path) {
  return '<svg viewBox="0 0 24 24" width="16" height="16" aria-hidden="true" focusable="false">' +
    `<path d="${path}" fill="none" stroke="currentColor" stroke-width="2" ` +
    'stroke-linecap="round" stroke-linejoin="round"/></svg>';
}

function el(tag, className) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  return node;
}
