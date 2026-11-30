// The one place untrusted text becomes HTML. The widget runs on the client's
// origin, so every answer, and every partial render of one being written, goes
// through DOMPurify after Markdown. AnswerBubble (MessageList.tsx) is the only
// caller (dangerouslySetInnerHTML); everything else React escapes.
import { marked } from 'marked';
import DOMPurify from 'dompurify';

export function renderAnswer(content: string): string {
  return DOMPurify.sanitize(marked.parse(content, { async: false }));
}
