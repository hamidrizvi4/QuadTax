'use client';

import { useEffect, useState } from 'react';
import Link from 'next/link';

import { Glass } from '@/components/Glass';
import { consentText, signConsent, type ConsentText } from '@/lib/filing';

/**
 * The IRS wants this on a screen of its own, with nothing filled in or ticked for the
 * filer (Rev. Proc. 2013-14). The words come from the engine, which records them.
 */
export function ConsentStep({ onDone }: { onDone: () => Promise<void> }) {
  const [text, setText] = useState<ConsentText | null>(null);
  const [name, setName] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  useEffect(() => {
    consentText().then(setText, (e: Error) => setError(e.message));
  }, []);

  async function sign(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError('');
    try {
      await signConsent(text!.version, name);
      await onDone();
    } catch (problem) {
      setError((problem as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div>
      <h1 className="display text-4xl sm:text-5xl">{text?.title ?? 'One moment'}</h1>
      {text && (
        <Glass radius={40} className="mt-10 px-6 py-8 sm:px-10 sm:py-10">
          <div className="grid max-w-2xl gap-4 text-[1.0625rem] leading-relaxed">
            {text.paragraphs.map((p) => (
              <p key={p}>{p}</p>
            ))}
          </div>
          <form onSubmit={sign} className="mt-8 border-t border-line pt-7">
            <label htmlFor="signature" className="block text-lg font-medium tracking-tight">
              Type your full name to sign
            </label>
            <input
              id="signature"
              className="field mt-2 w-full max-w-md"
              value={name}
              onChange={(e) => setName(e.target.value)}
              autoComplete="off"
              maxLength={100}
              required
            />
            <p className="mt-2 text-sm text-muted">We add today&apos;s date. You can save a copy afterwards.</p>
            <div className="mt-6 flex flex-wrap gap-3">
              <button type="submit" className="btn btn-primary" disabled={busy || name.trim().length < 3}>
                I agree
              </button>
              <Link href="/" className="btn btn-quiet">I do not agree</Link>
            </div>
          </form>
        </Glass>
      )}
      {error && <p role="alert" className="mt-5 text-visa">{error}</p>}
    </div>
  );
}
