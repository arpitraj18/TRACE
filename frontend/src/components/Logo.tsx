// TRACE mark: a signal path branching from one node, with a single "pixel" as the detection point.
export function Logo({ size = 22 }: { size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" aria-hidden="true">
      <path d="M5 4v15M5 12a5 5 0 0 1 5-5h5" stroke="#8b949e" strokeWidth="2" fill="none" strokeLinecap="round" />
      <circle cx="5" cy="4" r="2.6" fill="#e6edf3" />
      <circle cx="5" cy="19.5" r="2.6" fill="#e6edf3" />
      <rect x="15.5" y="4.5" width="5" height="5" fill="#2f81f7" />
    </svg>
  );
}
