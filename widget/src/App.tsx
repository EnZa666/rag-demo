// The widget: launcher and panel. Owns the panel state; the chat itself is
// useChat.ts over connection.ts.
import { useEffect, useLayoutEffect, useRef, useState, type KeyboardEvent } from 'react';
import { Header } from './Header';
import { InputArea } from './InputArea';
import { MessageList } from './MessageList';
import { ChatIcon } from './icons';
import type { Settings } from './settings';
import { parseBool, parseState, type PanelState, type Store } from './store';
import { useChat } from './useChat';

const PANEL_ID = 'rw-panel';

// Panel state is one of 'closed', 'compact' or 'large'. Every change goes
// through changeState(), which also saves it for the next page in this tab.
// Sizes live in the CSS, keyed on data-state; below 640 px an open panel
// fills the screen. A token is requested only while the panel is open and the
// tab is visible; nothing stays open between answers (PER-61). See chat.sync().
export function App({ settings, store }: { settings: Settings; store: Store }) {
  const { apiUrl, position, offset, primaryColor, title, greeting, slackJoinUrl } = settings;

  // Restore this tab's panel state. An answer that arrived while closed shows
  // the unread dot; opening the panel clears it.
  const [restored] = useState(() => {
    const state = store.read('state', parseState, 'closed' as PanelState);
    const unread = store.read('unread', parseBool, false);
    return { state, unread: state === 'closed' && unread };
  });
  const [panel, setPanel] = useState<PanelState>(restored.state);
  const [unread, setUnreadState] = useState(restored.unread);
  // Mirrors for the connection's callbacks, which outlive any one render.
  const panelRef = useRef(restored.state);
  const unreadRef = useRef(restored.unread);

  const rootRef = useRef<HTMLDivElement | null>(null);
  const launcherRef = useRef<HTMLButtonElement | null>(null);
  const focusNext = useRef<'input' | 'launcher' | null>(null);

  function setUnread(value: boolean): void {
    unreadRef.current = value;
    store.set('unread', String(value));
    setUnreadState(value);
  }

  const chat = useChat({
    apiUrl,
    store,
    onAnswer: () => { if (panelRef.current === 'closed') setUnread(true); },
    // Whether anyone is looking at the chat. Only then are token requests
    // (and their retries) made.
    isActive: () => panelRef.current !== 'closed' && document.visibilityState !== 'hidden',
  });

  function changeState(next: PanelState): void {
    const prev = panelRef.current;
    panelRef.current = next;
    store.set('state', next);
    setPanel(next);
    const open = next !== 'closed';
    if (open && unreadRef.current) setUnread(false);
    chat.sync();
    if (open && prev === 'closed') focusNext.current = 'input';
    if (!open && prev !== 'closed') focusNext.current = 'launcher';
  }

  // Focus moves once the panel is shown or hidden.
  useLayoutEffect(() => {
    const target = focusNext.current;
    focusNext.current = null;
    if (target === 'input') chat.inputRef.current?.focus();
    if (target === 'launcher') launcherRef.current?.focus();
  }, [panel]);

  // CSS custom properties go in through the CSSOM only (no style attribute
  // markup, so strict CSPs without 'unsafe-inline' allow them).
  useLayoutEffect(() => {
    const root = rootRef.current;
    if (!root) return;
    root.style.setProperty('--offset', `${offset}px`);
    root.style.setProperty('--primary', primaryColor);
  }, [offset, primaryColor]);

  // Save the restored state and get a token if it is open. The restored state
  // does not take focus from wherever the host page put it.
  useEffect(() => {
    store.set('unread', String(restored.unread));
    store.set('state', restored.state);
    chat.sync();
    const onVisibility = (): void => chat.sync();
    document.addEventListener('visibilitychange', onVisibility);
    return () => document.removeEventListener('visibilitychange', onVisibility);
  }, []);

  // Esc steps down one level: large → compact → closed. Only keys pressed
  // inside the widget count; the host page keeps its own Esc.
  function onKeyDown(e: KeyboardEvent<HTMLDivElement>): void {
    if (e.key !== 'Escape' || panelRef.current === 'closed') return;
    e.preventDefault();
    changeState(panelRef.current === 'large' ? 'compact' : 'closed');
  }

  const open = panel !== 'closed';
  const large = panel === 'large';

  return (
    <div className="rw" ref={rootRef} data-position={position} data-state={panel} onKeyDown={onKeyDown}>
      <div className="panel" id={PANEL_ID} hidden={!open} role="dialog" aria-label={title}>
        <Header
          title={title}
          status={chat.status}
          large={large}
          corpus={chat.corpus}
          corpusDisabled={!chat.inputEnabled}
          onToggleSize={() => changeState(large ? 'compact' : 'large')}
          onMinimise={() => changeState('closed')}
          onPickCorpus={chat.switchCorpus}
        />
        <MessageList
          listRef={chat.messagesRef}
          greeting={greeting}
          corpus={chat.corpus}
          startersHidden={chat.startersHidden}
          messages={chat.messages}
          thinking={chat.thinking}
          progress={chat.progress}
          stream={chat.stream}
          onAsk={chat.askStarter}
          atBottom={chat.atBottom}
          onJump={keyboard => {
            chat.jumpToLatest();
            // The button hides once at the bottom; keyboard focus goes on to the input.
            if (keyboard) chat.inputRef.current?.focus();
          }}
        />
        <InputArea
          formRef={chat.formRef}
          inputRef={chat.inputRef}
          initialValue={chat.initialInput}
          connected={chat.connected}
          enabled={chat.inputEnabled}
          slackJoinUrl={slackJoinUrl}
          onSubmit={chat.submit}
        />
      </div>
      <button
        ref={launcherRef}
        type="button"
        className="launcher"
        aria-label={unread ? 'Open chat (new reply)' : 'Open chat'}
        aria-expanded={open}
        aria-controls={PANEL_ID}
        onClick={() => changeState(panelRef.current === 'closed' ? 'compact' : 'closed')}
      >
        <ChatIcon />
        <span className="unread-dot" hidden={!unread} />
      </button>
    </div>
  );
}
