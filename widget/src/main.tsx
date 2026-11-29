// Embeddable chat widget (PER-14), a React app since PER-46. Load it on any
// page with:
//
//   <script type="module" src="/widget/rag-widget.js" data-rag-widget></script>
//
// Optional settings on the same tag (PER-18): data-api-url, data-position
// (bottom-right | bottom-left), data-offset (0-200 px), data-title,
// data-primary-color (#rgb | #rrggbb), data-greeting, data-slack-join-url.
// Invalid values fall back to the default with one console warning each.
//
// It renders into an open shadow root on #rag-widget-root, so host page CSS
// cannot reach the widget and widget CSS cannot reach the page. A closed
// widget makes no API calls: it connects on first open.
// See docs/floating-widget/spec.md.
//
// The stylesheet import makes Vite emit rag-widget.css (it is not injected;
// it is linked into the shadow root below).
import './rag-widget.css';
import { createRoot } from 'react-dom/client';
import { App } from './App';
import { readSettings, type Settings } from './settings';
import { createStore } from './store';

const ROOT_ID = 'rag-widget-root';

// Module scripts have no document.currentScript, so the tag is found by its
// marker attribute. Only one widget per page: the first tag wins.
const scriptTags = document.querySelectorAll('script[data-rag-widget]');
const scriptTag = scriptTags[0];

if (!scriptTag) {
  console.warn('rag-widget: no <script data-rag-widget> tag found; widget not started.');
} else {
  warnExtraTags(scriptTags);
  // A second tag with a different src loads this module again; it finds the
  // widget already there and stops (warnExtraTags has already said why).
  if (!document.getElementById(ROOT_ID)) {
    const begin = (): void => start(readSettings(scriptTag));
    if (document.body) begin();
    else document.addEventListener('DOMContentLoaded', begin, { once: true });
  }
}

function warnExtraTags(tags: NodeListOf<Element>): void {
  const extras = [...tags].slice(1).filter(t => !t.hasAttribute('data-rag-widget-ignored'));
  if (extras.length === 0) return;
  extras.forEach(t => t.setAttribute('data-rag-widget-ignored', ''));
  console.warn(
    `rag-widget: only one widget per page; ignoring ${extras.length} extra ` +
    '<script data-rag-widget> tag(s).',
  );
}

function start(settings: Settings): void {
  const { position, offset } = settings;

  // Inline !important so host page rules (even !important ones on `*` or
  // `div`) cannot move or hide the widget. The corner and offset go in as
  // custom properties: `all: initial` in :host resets right/left/bottom, so
  // :host reads them back from these variables (see rag-widget.css).
  const host = document.createElement('div');
  host.id = ROOT_ID;
  const left = position === 'bottom-left';
  for (const [prop, value] of [
    ['all', 'initial'],
    ['position', 'fixed'],
    ['z-index', '2147483000'],
    ['display', 'block'],
    ['--rw-bottom', `${offset}px`],
    ['--rw-right', left ? 'auto' : `${offset}px`],
    ['--rw-left', left ? `${offset}px` : 'auto'],
  ]) {
    host.style.setProperty(prop, value, 'important');
  }
  const shadow = host.attachShadow({ mode: 'open' });

  const css = document.createElement('link');
  css.rel = 'stylesheet';
  // @vite-ignore keeps this a runtime URL next to the served bundle; without it
  // Vite would inline the stylesheet as a data: URL, which strict CSPs block.
  css.href = new URL(/* @vite-ignore */ './rag-widget.css', import.meta.url).href;
  shadow.appendChild(css);

  document.body.appendChild(host);
  // React renders straight into the shadow root, after the <link>.
  createRoot(shadow).render(<App settings={settings} store={createStore()} />);
}
