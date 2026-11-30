// The message list: greeting, starter questions, the conversation and the
// "Thinking" bubble while an answer is on its way (with the progress step's
// text once a streamed turn reports one). Once the sources of a streamed answer
// arrive, that bubble becomes the answer being written: chips, then the text
// as it grows (PER-54). Scrolled up away from the newest message, a round
// "jump to latest" button shows over the bottom of the list (PER-56).
import { useMemo, type MouseEvent, type RefObject } from 'react';
import { renderAnswer } from './answer';
import { ChevronDownIcon } from './icons';
import { STARTERS } from './starters';
import type { CorpusId } from './store';
import type { ProgressStage } from './connection';
import { PROGRESS_TEXT, type ChatMessage, type StreamPreview } from './useChat';

// An assistant answer, final or still being written (non-empty content).
function AnswerBubble({ className, content }: { className: string; content: string }) {
  const html = useMemo(() => renderAnswer(content), [content]);
  // The only HTML from data: sanitized Markdown (answer.ts).
  return <div className={className} dangerouslySetInnerHTML={{ __html: html }} />;
}

function Citations({ citations }: { citations: string[] }) {
  if (citations.length === 0) return null;
  return (
    <div className="citations">
      {citations.map((c, i) => <span key={i} className="citation-chip" title={c}>{c}</span>)}
    </div>
  );
}

function Message({ message }: { message: ChatMessage }) {
  const { role, content, citations, refusal, escalated } = message;
  const bubbleClass = 'bubble' + (refusal ? ' refusal' : '') + (escalated ? ' escalated' : '');
  return (
    <div className={`message ${role}`}>
      {role === 'assistant' && content
        ? <AnswerBubble className={bubbleClass} content={content} />
        : <div className={bubbleClass}>{content}</div>}
      <Citations citations={citations} />
    </div>
  );
}

function ThinkingBubble({ progress }: { progress: ProgressStage | null }) {
  return progress === null
    ? <div className="bubble thinking">Thinking</div>
    : <div className="bubble thinking progress">{PROGRESS_TEXT[progress]}</div>;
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
  listRef, greeting, corpus, startersHidden, messages, thinking, progress, stream, onAsk,
  atBottom, onJump,
}: {
  listRef: RefObject<HTMLDivElement | null>;
  greeting: string;
  corpus: CorpusId;
  startersHidden: boolean;
  messages: ChatMessage[];
  thinking: boolean;
  progress: ProgressStage | null;
  stream: StreamPreview | null;
  onAsk(question: string): void;
  atBottom: boolean;
  /** keyboard: the button was pressed with the keyboard (not clicked or tapped). */
  onJump(keyboard: boolean): void;
}) {
  return (
    <div className="messages-wrap">
      <div className="messages" aria-live="polite" aria-label="Chat messages" ref={listRef}>
        <div className="message assistant">
          <div className="bubble">{greeting}</div>
        </div>
        <Starters corpus={corpus} hidden={startersHidden} onAsk={onAsk} />
        {messages.map(m => <Message key={m.id} message={m} />)}
        {thinking && (stream === null
          ? (
            <div className="message assistant">
              <ThinkingBubble progress={progress} />
            </div>
          ) : (
            <div className="message assistant streaming">
              {stream.content
                ? <AnswerBubble className="bubble" content={stream.content} />
                : <ThinkingBubble progress={progress} />}
              <Citations citations={stream.citations} />
            </div>
          ))}
      </div>
      <button
        type="button"
        className="jump-latest"
        aria-label="Jump to latest message"
        hidden={atBottom}
        onClick={(e: MouseEvent<HTMLButtonElement>) => onJump(e.detail === 0)}
      >
        <ChevronDownIcon />
      </button>
    </div>
  );
}
