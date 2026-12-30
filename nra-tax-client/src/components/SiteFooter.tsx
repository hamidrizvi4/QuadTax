import Link from 'next/link';

import { CONTACT_EMAIL } from '@/lib/site';

import { Logo } from './Logo';

export function SiteFooter() {
  return (
    <footer className="border-t border-line">
      <div className="mx-auto grid max-w-6xl gap-8 px-5 py-12 text-sm text-muted sm:grid-cols-[1fr_auto] sm:px-8">
        <div>
          <Logo />
          <p className="mt-4 max-w-md">
            QuadTax prepares forms from what you give it. It is not a law or accounting firm and is
            not part of the IRS. You check, sign and mail your return.
          </p>
          <p className="mt-4">
            <a href={`mailto:${CONTACT_EMAIL}`} className="underline underline-offset-4 hover:text-ink">
              {CONTACT_EMAIL}
            </a>
          </p>
        </div>
        <nav className="flex gap-6 sm:flex-col sm:gap-3" aria-label="Footer">
          <Link href="/file" className="hover:text-ink">Start my return</Link>
          <Link href="/blog" className="hover:text-ink">Articles</Link>
          <Link href="/#questions" className="hover:text-ink">Questions</Link>
        </nav>
      </div>
    </footer>
  );
}
