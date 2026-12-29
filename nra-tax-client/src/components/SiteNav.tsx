import Link from 'next/link';

import { Glass } from './Glass';
import { Logo } from './Logo';

const LINKS = [
  { href: '/#how', label: 'How it works' },
  { href: '/#forms', label: 'Forms' },
  { href: '/#questions', label: 'Questions' },
];

export function SiteNav() {
  return (
    <div className="fixed inset-x-0 top-3 z-50 flex justify-center px-3 sm:top-5">
      <Glass as="header" radius={30} blur={12} className="w-full max-w-3xl">
        <nav className="flex h-15 items-center justify-between pl-5 pr-1.5" aria-label="Main">
          <Logo />
          <div className="hidden items-center gap-7 text-[0.95rem] text-ink/75 md:flex">
            {LINKS.map((l) => (
              <Link key={l.href} href={l.href} className="rounded transition-colors hover:text-ink">
                {l.label}
              </Link>
            ))}
          </div>
          <Link href="/file" className="btn btn-primary px-5">
            Start my return
          </Link>
        </nav>
      </Glass>
    </div>
  );
}
