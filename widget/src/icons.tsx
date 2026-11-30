// Constant SVG icons, never user data: the launcher's chat bubble and the
// header's enlarge, shrink and minimise strokes, and the message list's
// "jump to latest" chevron.

export function ChatIcon() {
  return (
    <svg viewBox="0 0 24 24" width="26" height="26" aria-hidden="true" focusable="false">
      <path fill="currentColor" d="M4 4h16a2 2 0 0 1 2 2v10a2 2 0 0 1-2 2H8l-4 4V6a2 2 0 0 1 2-2z" />
    </svg>
  );
}

function StrokeIcon({ path }: { path: string }) {
  return (
    <svg viewBox="0 0 24 24" width="16" height="16" aria-hidden="true" focusable="false">
      <path
        d={path} fill="none" stroke="currentColor" strokeWidth="2"
        strokeLinecap="round" strokeLinejoin="round"
      />
    </svg>
  );
}

export const EnlargeIcon = () => <StrokeIcon path="M4 10V4h6M20 14v6h-6M4 4l6 6M20 20l-6-6" />;
export const ShrinkIcon = () => <StrokeIcon path="M10 4v6H4M14 20v-6h6M4 4l6 6M20 20l-6-6" />;
export const MinimiseIcon = () => <StrokeIcon path="M5 12h14" />;
export const ChevronDownIcon = () => <StrokeIcon path="M6 9l6 6 6-6" />;
