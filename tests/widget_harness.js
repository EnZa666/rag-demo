// Runs static/widget.js in a Node vm with fake timers, fetch, WebSocket and DOM,
// then checks one reconnect scenario. Usage: node tests/widget_harness.js <scenario>
// Driven by tests/test_widget.py; exits non-zero when an assertion fails.
'use strict';

const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const WIDGET = fs.readFileSync(path.join(__dirname, '..', 'static', 'widget.js'), 'utf8');
const SESSION_ID = 'sess-1234';
const MINUTE = 60000;

function fakeElement() {
  const el = {
    value: '', disabled: false, textContent: '', innerHTML: '', href: '',
    style: {}, dataset: {}, children: [], listeners: {},
    classList: { add() {}, remove() {} },
    appendChild(child) { el.children.push(child); return child; },
    remove() {},
    addEventListener(type, fn) { (el.listeners[type] ||= []).push(fn); },
    dispatchEvent(evt) { (el.listeners[evt.type] || []).forEach(fn => fn(evt)); },
    scrollTop: 0, scrollHeight: 0,
  };
  return el;
}

function makeWorld({ tokenStatus = () => 200 } = {}) {
  let now = 0;
  let timers = [];
  let nextTimerId = 1;
  const fetches = [];   // {t, url, body}
  const sockets = [];

  const elements = {};
  const getEl = id => (elements[id] ||= fakeElement());

  class FakeWebSocket {
    constructor(url, protocols) {
      this.url = url;
      // Copied into this realm: vm arrays fail deepStrictEqual on prototype.
      this.protocols = JSON.parse(JSON.stringify(protocols));
      this.sent = [];
      this.readyState = 0;
      sockets.push(this);
    }
    send(data) {
      assert.equal(this.readyState, 1, 'send on a socket that is not open');
      this.sent.push(JSON.parse(data));
    }
    close() {}
    // Test controls
    open() { this.readyState = 1; this.onopen && this.onopen(); }
    serverClose(code) { this.readyState = 3; this.onclose && this.onclose({ code }); }
    failHandshake() {
      this.readyState = 3;
      this.onerror && this.onerror({});
      this.onclose && this.onclose({ code: 1006 });
    }
    reply(answer) { this.onmessage && this.onmessage({ data: JSON.stringify({ answer, citations: [] }) }); }
  }
  FakeWebSocket.OPEN = 1;

  const context = {
    sessionStorage: { getItem: () => SESSION_ID, setItem() {} },
    crypto: { randomUUID: () => SESSION_ID },
    location: { protocol: 'http:', host: 'localhost:8000' },
    document: {
      getElementById: getEl,
      querySelectorAll: () => [],
      querySelector: () => null,
      createElement: () => fakeElement(),
    },
    DOMPurify: { sanitize: s => s },
    marked: { parse: s => s },
    Event: class { constructor(type) { this.type = type; } },
    Date: { now: () => now },
    setTimeout(fn, ms) {
      const id = nextTimerId++;
      timers.push({ id, at: now + (ms || 0), fn });
      return id;
    },
    clearTimeout(id) { timers = timers.filter(t => t.id !== id); },
    WebSocket: FakeWebSocket,
    JSON,
    Math,
    Error,
    async fetch(url, opts) {
      fetches.push({ t: now, url, method: opts.method, body: JSON.parse(opts.body) });
      const status = tokenStatus(fetches.length);
      return {
        ok: status === 200,
        status,
        json: async () => ({ token: `tok-${fetches.length}`, expires_at: 0 }),
      };
    },
  };

  const flush = () => new Promise(resolve => setImmediate(resolve));

  const world = {
    fetches, sockets, el: getEl,
    get now() { return now; },
    last: () => sockets[sockets.length - 1],
    async settle() { for (let i = 0; i < 5; i++) await flush(); },
    // Run every timer due within `ms`, in order, settling promises in between.
    async advance(ms) {
      const end = now + ms;
      await world.settle();
      for (;;) {
        timers.sort((a, b) => a.at - b.at || a.id - b.id);
        const due = timers[0];
        if (!due || due.at > end) break;
        timers.shift();
        now = due.at;
        due.fn();
        await world.settle();
      }
      now = end;
    },
    async submit(query) {
      getEl('user-input').value = query;
      getEl('chat-form').dispatchEvent({ type: 'submit', preventDefault() {} });
      await world.settle();
    },
  };

  vm.createContext(context);
  vm.runInContext(WIDGET, context);
  return world;
}

// Largest number of token requests in any 60-second window.
function maxPerMinute(fetches) {
  let max = 0;
  for (const f of fetches) {
    max = Math.max(max, fetches.filter(g => g.t >= f.t && g.t < f.t + MINUTE).length);
  }
  return max;
}

const scenarios = {
  async token_requested_before_connect() {
    const w = makeWorld();
    await w.settle();
    assert.equal(w.fetches.length, 1);
    assert.deepEqual(w.fetches[0], { t: 0, url: '/auth/session', method: 'POST', body: { session_id: SESSION_ID } });
    assert.equal(w.sockets.length, 1);
    assert.equal(w.last().url, `ws://localhost:8000/ws/${SESSION_ID}`);
    assert.deepEqual(w.last().protocols, ['bearer', 'tok-1']);
    assert.ok(!w.last().url.includes('tok-'), 'token must not appear in the URL');
  },

  async resends_once_after_4401() {
    const w = makeWorld();
    await w.settle();
    const first = w.last();
    first.open();
    await w.submit('q1');
    assert.equal(first.sent.length, 1);
    const payload = first.sent[0];
    assert.deepEqual(payload, { query: 'q1', corpus_id: 'customer_support', transcript: 'User: q1\n' });

    first.serverClose(4401);
    await w.advance(0);          // reconnects right away with a new token
    assert.equal(w.fetches.length, 2);
    const second = w.last();
    assert.notEqual(second, first);
    assert.deepEqual(second.protocols, ['bearer', 'tok-2']);
    second.open();
    assert.deepEqual(second.sent, [payload], 'pending message resent exactly once');

    second.reply('a1');
    await w.advance(10 * MINUTE);
    assert.equal(w.sockets.length, 2, 'no further reconnects after the answer');
    assert.equal(second.sent.length, 1, 'answered message is not sent again');
    assert.equal(w.el('user-input').disabled, false);

    await w.submit('q2');
    assert.equal(second.sent[1].transcript, 'User: q1\nAssistant: a1\nUser: q2\n');
  },

  async other_close_does_not_resend() {
    const w = makeWorld();
    await w.settle();
    const first = w.last();
    first.open();
    await w.submit('q1');
    first.serverClose(1006);     // the server may already have run the graph
    assert.equal(w.el('user-input').value, 'q1', 'unanswered question goes back to the input');
    assert.equal(w.el('user-input').disabled, false);

    await w.advance(3000);       // existing 3-second retry, with a new token
    assert.equal(w.fetches.length, 2);
    const second = w.last();
    second.open();
    assert.deepEqual(second.sent, [], 'not resent automatically');

    await w.submit('q1');
    assert.equal(second.sent.length, 1);
    assert.equal(second.sent[0].transcript, 'User: q1\n', 'no duplicate user line in the transcript');
  },

  async handshake_failure_after_4401_keeps_message() {
    const w = makeWorld();
    await w.settle();
    w.last().open();
    await w.submit('q1');
    const payload = w.last().sent[0];
    w.last().serverClose(4401);
    await w.advance(0);
    w.last().failHandshake();    // e.g. a deploy in progress
    await w.advance(3000);
    const third = w.last();
    assert.equal(w.sockets.length, 3);
    third.open();
    assert.deepEqual(third.sent, [payload]);
    const total = w.sockets.reduce((n, s) => n + s.sent.length, 0);
    assert.equal(total, 2, 'sent once originally and once after reconnecting');
  },

  async submit_while_pending_is_ignored() {
    const w = makeWorld();
    await w.settle();
    w.last().open();
    await w.submit('q1');
    await w.submit('q1 again');
    assert.equal(w.last().sent.length, 1);
  },

  async failing_handshakes_stay_under_token_limit() {
    const w = makeWorld();
    await w.settle();
    for (let i = 0; i < 400; i++) {
      if (w.last().readyState === 0) w.last().failHandshake();
      await w.advance(1000);
    }
    assert.ok(w.fetches.length >= 8, `kept retrying (${w.fetches.length} requests)`);
    assert.ok(maxPerMinute(w.fetches) <= 5, `max ${maxPerMinute(w.fetches)} token requests per minute`);
    const gaps = w.fetches.slice(1).map((f, i) => f.t - w.fetches[i].t);
    assert.deepEqual(gaps.slice(0, 5), [3000, 6000, 12000, 24000, 48000]);
    assert.ok(Math.max(...gaps) <= 60000, 'backoff is capped at 60 s');
  },

  async rate_limited_token_requests_back_off() {
    const w = makeWorld({ tokenStatus: n => (n === 1 ? 200 : 429) });
    await w.settle();
    w.last().open();
    await w.submit('q1');
    w.last().serverClose(4401);
    await w.advance(10 * MINUTE);
    assert.equal(w.sockets.length, 1, 'no socket without a token');
    assert.ok(maxPerMinute(w.fetches) <= 6, `max ${maxPerMinute(w.fetches)} token requests per minute`);
    assert.ok(w.fetches.length <= 15, `${w.fetches.length} token requests in 10 minutes`);
  },

  async repeated_4401_backs_off() {
    const w = makeWorld();
    await w.settle();
    w.last().open();
    await w.submit('q1');
    // A server that closes every message with 4401 (e.g. a broken clock).
    for (let i = 0; i < 600; i++) {
      const s = w.last();
      if (s.readyState === 0) s.open();
      if (s.readyState === 1 && s.sent.length > 0) s.serverClose(4401);
      await w.advance(1000);
    }
    assert.ok(maxPerMinute(w.fetches) <= 6, `max ${maxPerMinute(w.fetches)} token requests per minute`);
  },

  async stable_connection_resets_backoff() {
    const w = makeWorld();
    await w.settle();
    for (let i = 0; i < 4; i++) {   // build up the backoff
      w.last().failHandshake();
      await w.advance(MINUTE);
    }
    w.last().open();
    await w.advance(2 * MINUTE);     // healthy for two minutes
    const before = w.fetches.length;
    w.last().serverClose(1006);
    await w.advance(3000);
    assert.equal(w.fetches.length, before + 1, 'reconnects after the base 3 s again');
  },
};

const name = process.argv[2];
if (!scenarios[name]) {
  console.error(`unknown scenario ${name}; known: ${Object.keys(scenarios).join(', ')}`);
  process.exit(2);
}
scenarios[name]().then(
  () => console.log(`ok ${name}`),
  err => { console.error(err); process.exit(1); },
);
