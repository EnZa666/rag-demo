'use strict';

(function () {
  // ── State ────────────────────────────────────────────────────────────────
  let sessionId = sessionStorage.getItem('rag_session_id');
  if (!sessionId) {
    sessionId = crypto.randomUUID();
    sessionStorage.setItem('rag_session_id', sessionId);
  }

  let activeCorpus = 'customer_support';
  let ws = null;
  let transcript = '';
  let thinking = null;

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

  // ── DOM refs ─────────────────────────────────────────────────────────────
  const messages = document.getElementById('messages');
  const form = document.getElementById('chat-form');
  const input = document.getElementById('user-input');
  const sendBtn = document.getElementById('send-btn');
  const statusEl = document.getElementById('status');
  const corpusBtns = document.querySelectorAll('.corpus-btn');
  const slackLink = document.getElementById('slack-link');
  const starterSection = document.getElementById('starter-questions');
  const starterChips = document.getElementById('starter-chips');

  // ── Starter questions ─────────────────────────────────────────────────────
  function renderStarters(corpus) {
    starterChips.innerHTML = '';
    (STARTERS[corpus] || []).forEach(q => {
      const chip = document.createElement('button');
      chip.classList.add('starter-chip');
      chip.type = 'button';
      chip.textContent = q;
      chip.addEventListener('click', () => {
        input.value = q;
        hideStarters();
        form.dispatchEvent(new Event('submit'));
      });
      starterChips.appendChild(chip);
    });
  }

  function hideStarters() {
    if (starterSection) starterSection.style.display = 'none';
  }

  renderStarters(activeCorpus);

  // ── Helpers ───────────────────────────────────────────────────────────────
  function setStatus(text, ok = true) {
    statusEl.textContent = text;
    statusEl.style.color = ok ? '#8bc34a' : '#ff5252';
  }

  function scrollBottom() {
    messages.scrollTop = messages.scrollHeight;
  }

  function appendMessage(role, content, opts = {}) {
    const wrap = document.createElement('div');
    wrap.classList.add('message', role);

    const bubble = document.createElement('div');
    bubble.classList.add('bubble');
    if (opts.refusal) bubble.classList.add('refusal');
    if (opts.escalated) bubble.classList.add('escalated');
    if (role === 'assistant' && content) {
      bubble.innerHTML = DOMPurify.sanitize(marked.parse(content));
    } else {
      bubble.textContent = content;
    }
    wrap.appendChild(bubble);

    if (opts.citations && opts.citations.length > 0) {
      const chips = document.createElement('div');
      chips.classList.add('citations');
      opts.citations.forEach(c => {
        const chip = document.createElement('span');
        chip.classList.add('citation-chip');
        chip.textContent = c;
        chip.title = c;
        chips.appendChild(chip);
      });
      wrap.appendChild(chips);
    }

    messages.appendChild(wrap);
    scrollBottom();
    return wrap;
  }

  function showThinking() {
    thinking = document.createElement('div');
    thinking.classList.add('message', 'assistant');
    const b = document.createElement('div');
    b.classList.add('bubble', 'thinking');
    b.textContent = 'Thinking';
    thinking.appendChild(b);
    messages.appendChild(thinking);
    scrollBottom();
  }

  function hideThinking() {
    if (thinking) { thinking.remove(); thinking = null; }
  }

  function setInputEnabled(enabled) {
    input.disabled = !enabled;
    sendBtn.disabled = !enabled;
  }

  // ── Corpus switcher ───────────────────────────────────────────────────────
  corpusBtns.forEach(btn => {
    btn.addEventListener('click', () => {
      corpusBtns.forEach(b => b.classList.remove('active'));
      btn.classList.add('active');
      activeCorpus = btn.dataset.corpus;
      transcript = '';  // reset transcript on corpus switch
      renderStarters(activeCorpus);
      if (starterSection) starterSection.style.display = '';
    });
  });

  // ── WebSocket ─────────────────────────────────────────────────────────────
  async function fetchToken() {
    const resp = await fetch('/auth/session', {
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
    setStatus('Disconnected — reconnecting…', false);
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
    }
    if (!input.value) input.value = pending.query;
    pending = null;
    hideThinking();
    setInputEnabled(true);
  }

  async function connect() {
    let token;
    try {
      token = await fetchToken();
    } catch (err) {
      retryLater();
      return;
    }

    const proto = location.protocol === 'https:' ? 'wss' : 'ws';
    // The token travels as a subprotocol, never in the URL: URLs end up in
    // access logs. The server answers with the "bearer" subprotocol only.
    const sock = new WebSocket(`${proto}://${location.host}/ws/${sessionId}`, ['bearer', token]);
    ws = sock;
    let openedAt = null;

    sock.onopen = () => {
      if (sock !== ws) return;
      openedAt = Date.now();
      setStatus('Connected');
      // A message is only still pending here after a 4401 close (the server
      // did not process it), possibly followed by connects that never opened,
      // so sending it again cannot answer it twice.
      if (pending) sock.send(JSON.stringify(pending));
    };

    sock.onclose = (evt) => {
      if (sock !== ws) return;
      ws = null;
      if (openedAt !== null && Date.now() - openedAt >= STABLE_MS) failures = 0;

      if (evt.code === CLOSE_TOKEN_EXPIRED) {
        expiredResends += 1;
        if (expiredResends === 1) {
          // Token expired: get a new one and resend right away.
          setStatus('Disconnected — reconnecting…', false);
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
      const data = JSON.parse(evt.data);
      appendMessage('assistant', data.answer || '', {
        citations: data.citations || [],
        refusal: data.refusal,
        escalated: data.escalated,
      });
      if (data.answer) {
        transcript += `Assistant: ${data.answer}\n`;
      }
      pending = null;
      failures = 0;
      expiredResends = 0;
      setInputEnabled(true);
    };
  }

  connect();

  // ── Send ─────────────────────────────────────────────────────────────────
  form.addEventListener('submit', (e) => {
    e.preventDefault();
    const query = input.value.trim();
    if (!query || pending || !ws || ws.readyState !== WebSocket.OPEN) return;

    hideStarters();
    appendMessage('user', query);
    showThinking();
    setInputEnabled(false);

    transcript += `User: ${query}\n`;
    pending = { query, corpus_id: activeCorpus, transcript };
    ws.send(JSON.stringify(pending));
    input.value = '';
  });

  // ── Slack join link (populated from meta tag if present) ──────────────────
  const joinUrl = document.querySelector('meta[name="slack-join-url"]');
  if (joinUrl) slackLink.href = joinUrl.content;
})();
