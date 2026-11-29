// ── Starter questions per corpus ─────────────────────────────────────────────
// Shown under the greeting until the first question. Keyed by CorpusId, so a
// corpus added to CORPORA (store.ts) without starters here fails `tsc`.
import type { CorpusId } from './store';

export const STARTERS: Record<CorpusId, readonly string[]> = {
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
