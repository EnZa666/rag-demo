// The message list: greeting, starter questions, the conversation and the
// "Thinking" bubble while an answer is on its way (with the progress step's
// text once a streamed turn reports one).
import { useMemo, type RefObject } from 'react';
import { renderAnswer } from './answer';
import { STARTERS } from './starters';
import type { CorpusId } from './store';
import type { ProgressStage } from './connection';
import { PROGRESS_TEXT, type ChatMessage } from './useChat';

function Message({ message }: { message: ChatMessage }) {
  const { role, content, citations, refusal, escalated } = message;
  const bubbleClass = 'bubble' + (refusal ? ' refusal' : '') + (escalated ? ' escalated' : '');
  const html = useMemo(
    () => (role === 'assistant' && content ? renderAnswer(content) : null),
    [role, content],
  );
  return (
    <div className={`message ${role}`}>
      {html !== null
        // The only HTML from data: sanitized Markdown (answer.ts).
        ? <div className={bubbleClass} dangerouslySetInnerHTML={{ __html: html }} />
        : <div className={bubbleClass}>{content}</div>}
      {citations.length > 0 && (
        <div className="citations">
          {citations.map((c, i) => <span key={i} className="citation-chip" title={c}>{c}</span>)}
        </div>
      )}
    </div>
  );
}

function Starters({ corpus, hidden, onAsk }: {
  corpus: CorpusId; hidden: boolean; onAsk(question: string): void;
}) {
  return (
    <div className="starter-questions" hidden={hidden}>
      <p className="starter-label">Try asking:</p>
      <div className="starter-chips">
        {STARTERS[corpus].map(q => (
          <button key={q} type="button" className="starter-chip" onClick={() => onAsk(q)}>{q}</button>
        ))}
      </div>
    </div>
  );
}

export function MessageList({
  listRef, greeting, corpus, startersHidden, messages, thinking, progress, onAsk,
}: {
  listRef: RefObject<HTMLDivElement | null>;
  greeting: string;
  corpus: CorpusId;
  startersHidden: boolean;
  messages: ChatMessage[];
  thinking: boolean;
  progress: ProgressStage | null;
  onAsk(question: string): void;
}) {
  return (
    <div className="messages" aria-live="polite" aria-label="Chat messages" ref={listRef}>
      <div className="message assistant">
        <div className="bubble">{greeting}</div>
      </div>
      <Starters corpus={corpus} hidden={startersHidden} onAsk={onAsk} />
      {messages.map(m => <Message key={m.id} message={m} />)}
      {thinking && (
        <div className="message assistant">
          {progress === null
            ? <div className="bubble thinking">Thinking</div>
            : <div className="bubble thinking progress">{PROGRESS_TEXT[progress]}</div>}
        </div>
      )}
    </div>
  );
}
