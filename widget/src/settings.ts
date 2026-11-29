// ── Settings from data-* attributes (PER-18) ────────────────────────────────
// Every value is checked; a bad one falls back to its default with exactly one
// console warning. Title and greeting are only ever used as text.
// No DOM-building code here (PER-49): it only reads attributes of the tag.

export type Position = 'bottom-right' | 'bottom-left';

export interface Settings {
  apiUrl: string;
  position: Position;
  offset: number;
  primaryColor: string;
  title: string;
  greeting: string;
  slackJoinUrl: string | null;
}

export const DEFAULTS = {
  position: 'bottom-right' as Position,
  offset: 20,
  title: 'Support',
  primaryColor: '#1a1a2e',
};

export const DEFAULT_GREETING =
  "Hello! I'm the Meridian Labs support assistant. Ask me anything about our " +
  "products, HR policies, or IT processes — I'll answer from our official documents " +
  'and show you exactly where the answer came from.';

/** Anything with getAttribute, normally the <script data-rag-widget> tag. */
export interface AttributeSource {
  getAttribute(name: string): string | null;
}

export function readSettings(tag: AttributeSource): Settings {
  const warn = (name: string, value: string, rule: string): void =>
    console.warn(`rag-widget: ignoring data-${name}="${value}" (${rule}); using the default.`);
  const attr = (name: string): string | null => tag.getAttribute(`data-${name}`);

  let apiUrl = location.origin;
  const rawApi = attr('api-url');
  if (rawApi !== null) {
    let url: URL | null = null;
    try { url = new URL(rawApi.trim()); } catch { /* relative or malformed */ }
    if (url && /^https?:$/.test(url.protocol) && !url.search && !url.hash &&
        !url.username && !url.password) {
      apiUrl = (url.origin + url.pathname).replace(/\/+$/, '');
    } else {
      warn('api-url', rawApi, 'must be an absolute http(s) URL without query or fragment');
    }
  }

  let position: Position = DEFAULTS.position;
  const rawPosition = attr('position');
  if (rawPosition !== null) {
    if (rawPosition === 'bottom-right' || rawPosition === 'bottom-left') position = rawPosition;
    else warn('position', rawPosition, 'must be bottom-right or bottom-left');
  }

  let offset = DEFAULTS.offset;
  const rawOffset = attr('offset');
  if (rawOffset !== null) {
    const n = /^\d{1,3}$/.test(rawOffset.trim()) ? Number(rawOffset.trim()) : NaN;
    if (n >= 0 && n <= 200) offset = n;
    else warn('offset', rawOffset, 'must be a whole number of pixels from 0 to 200');
  }

  let primaryColor = DEFAULTS.primaryColor;
  const rawColor = attr('primary-color');
  if (rawColor !== null) {
    if (/^#(?:[0-9a-f]{3}|[0-9a-f]{6})$/i.test(rawColor.trim())) primaryColor = rawColor.trim();
    else warn('primary-color', rawColor, 'must be #rgb or #rrggbb');
  }

  const text = (name: string, fallback: string): string => {
    const raw = attr(name);
    if (raw === null) return fallback;
    if (raw.trim()) return raw.trim();
    warn(name, raw, 'must not be empty');
    return fallback;
  };

  let slackJoinUrl: string | null = null;
  const rawSlack = attr('slack-join-url');
  if (rawSlack !== null) {
    let url: URL | null = null;
    try { url = new URL(rawSlack.trim()); } catch { /* malformed */ }
    if (url && url.protocol === 'https:') slackJoinUrl = url.href;
    else warn('slack-join-url', rawSlack, 'must be an https URL');
  }

  return {
    apiUrl,
    position,
    offset,
    primaryColor,
    title: text('title', DEFAULTS.title),
    greeting: text('greeting', DEFAULT_GREETING),
    slackJoinUrl,
  };
}
