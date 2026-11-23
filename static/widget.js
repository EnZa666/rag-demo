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
  function connect() {
    const proto = location.protocol === 'https:' ? 'wss' : 'ws';
    ws = new WebSocket(`${proto}://${location.host}/ws/${sessionId}`);

    ws.onopen = () => setStatus('Connected');
    ws.onclose = () => {
      setStatus('Disconnected — reconnecting…', false);
      setTimeout(connect, 3000);
    };
    ws.onerror = () => setStatus('Connection error', false);

    ws.onmessage = (evt) => {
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
      setInputEnabled(true);
    };
  }

  connect();

  // ── Send ─────────────────────────────────────────────────────────────────
  form.addEventListener('submit', (e) => {
    e.preventDefault();
    const query = input.value.trim();
    if (!query || !ws || ws.readyState !== WebSocket.OPEN) return;

    hideStarters();
    appendMessage('user', query);
    showThinking();
    setInputEnabled(false);

    transcript += `User: ${query}\n`;
    ws.send(JSON.stringify({ query, corpus_id: activeCorpus, transcript }));
    input.value = '';
  });

  // ── Slack join link (populated from meta tag if present) ──────────────────
  const joinUrl = document.querySelector('meta[name="slack-join-url"]');
  if (joinUrl) slackLink.href = joinUrl.content;
})();
