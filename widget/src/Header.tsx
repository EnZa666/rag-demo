// Panel header: title, connection status, enlarge/shrink and minimise, and
// the corpus picker.
import { EnlargeIcon, MinimiseIcon, ShrinkIcon } from './icons';
import { CORPORA, type CorpusId } from './store';
import type { ChatStatus } from './useChat';

function CorpusPicker({ active, disabled, onPick }: {
  active: CorpusId; disabled: boolean; onPick(corpus: CorpusId): void;
}) {
  return (
    <div className="corpus-switcher">
      {CORPORA.map(([id, label]) => (
        <button
          key={id}
          type="button"
          className={id === active ? 'corpus-btn active' : 'corpus-btn'}
          data-corpus={id}
          // No switch while an answer is on its way: it belongs to the
          // current conversation, which a switch would clear.
          disabled={disabled}
          onClick={() => onPick(id)}
        >
          {label}
        </button>
      ))}
    </div>
  );
}

export function Header({
  title, status, large, corpus, corpusDisabled, onToggleSize, onMinimise, onPickCorpus,
}: {
  title: string;
  status: ChatStatus;
  large: boolean;
  corpus: CorpusId;
  corpusDisabled: boolean;
  onToggleSize(): void;
  onMinimise(): void;
  onPickCorpus(corpus: CorpusId): void;
}) {
  return (
    <header className="header">
      <div className="header-top">
        <span className="title">{title}</span>
        <div className="header-actions">
          <span className={status.ok ? 'status' : 'status error'} role="status">{status.text}</span>
          {/* Enlarge/shrink is one button whose label and icon follow the state. */}
          <button
            type="button"
            className="icon-btn size-btn"
            aria-label={large ? 'Shrink chat' : 'Enlarge chat'}
            title={large ? 'Shrink' : 'Enlarge'}
            onClick={onToggleSize}
          >
            {large ? <ShrinkIcon /> : <EnlargeIcon />}
          </button>
          <button
            type="button"
            className="icon-btn minimise-btn"
            aria-label="Minimise chat"
            title="Minimise"
            onClick={onMinimise}
          >
            <MinimiseIcon />
          </button>
        </div>
      </div>
      <CorpusPicker active={corpus} disabled={corpusDisabled} onPick={onPickCorpus} />
    </header>
  );
}
