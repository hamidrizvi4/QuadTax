import Link from 'next/link';

/** Four squares; the filled one is ours. */
export function Logo() {
  return (
    <Link href="/" className="flex items-center gap-2.5 rounded-lg text-[1.05rem] font-semibold tracking-tight">
      <svg viewBox="0 0 20 20" className="size-5" aria-hidden>
        <g fill="none" stroke="currentColor" strokeWidth="1.6">
          <rect x="1" y="1" width="7.4" height="7.4" rx="2.2" />
          <rect x="11.6" y="1" width="7.4" height="7.4" rx="2.2" />
          <rect x="1" y="11.6" width="7.4" height="7.4" rx="2.2" />
        </g>
        <rect x="10.8" y="10.8" width="9" height="9" rx="2.8" className="fill-pen" />
      </svg>
      QuadTax
    </Link>
  );
}
