// The question box, Send, and the optional Slack join link.
import type { FormEvent, RefObject } from 'react';

export function InputArea({
  formRef, inputRef, initialValue, connected, enabled, slackJoinUrl, onSubmit,
}: {
  formRef: RefObject<HTMLFormElement | null>;
  inputRef: RefObject<HTMLInputElement | null>;
  initialValue: string;
  connected: boolean;
  enabled: boolean;
  slackJoinUrl: string | null;
  onSubmit(e: FormEvent<HTMLFormElement>): void;
}) {
  // The input is usable only once a token is held. It is made read-only and
  // aria-disabled (not `disabled`) so it can still take focus when the panel
  // opens; Send is disabled. `enabled` is the separate "waiting for an
  // answer" lock. The value is uncontrolled (see useChat.ts).
  return (
    <footer className="input-area">
      <form className="input-form" autoComplete="off" ref={formRef} onSubmit={onSubmit}>
        <input
          ref={inputRef}
          className="text-input"
          name="question"
          type="text"
          placeholder="Ask a question…"
          maxLength={500}
          aria-label="Your question"
          defaultValue={initialValue}
          disabled={!enabled}
          readOnly={!connected}
          aria-disabled={String(!connected || !enabled) as 'true' | 'false'}
        />
        <button className="send-btn" type="submit" aria-label="Send" disabled={!connected || !enabled}>
          Send
        </button>
      </form>
      {slackJoinUrl && (
        <p className="footer-note">
          Watch escalations arrive in real time → <a href={slackJoinUrl} target="_blank" rel="noopener">
            Join demo Slack workspace
          </a>
        </p>
      )}
    </footer>
  );
}
