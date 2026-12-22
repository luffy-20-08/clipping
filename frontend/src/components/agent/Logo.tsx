/** The Hookline mark: a fish hook whose barb is a play button. The browser icon (src/app/icon.svg) is the same drawing. */
export default function Logo({ className = 'h-8 w-8' }: { className?: string }) {
  return (
    <svg viewBox="0 0 64 64" className={className} aria-hidden focusable="false">
      <rect width="64" height="64" rx="13" fill="var(--sign)" />
      <g fill="none" stroke="var(--sign-ink)" strokeLinecap="round" strokeLinejoin="round">
        <circle cx="45" cy="14" r="4.5" strokeWidth="5" />
        <path d="M45 22V39A14 14 0 0 1 17 39V34" strokeWidth="7" />
        <path d="M16 20V34L28 27Z" fill="var(--sign-ink)" strokeWidth="5" />
      </g>
    </svg>
  );
}
