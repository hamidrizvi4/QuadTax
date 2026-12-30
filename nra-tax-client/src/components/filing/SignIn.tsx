'use client';

import { useState, useSyncExternalStore } from 'react';
import { browserSupportsWebAuthn } from '@simplewebauthn/browser';
import { Fingerprint } from 'lucide-react';

import { Glass } from '@/components/Glass';
import { createPasskey, signIn } from '@/lib/filing';

/** ``again``: the filer was signed out in the middle of a return. */
export function SignInStep({ again, onDone }: { again: boolean; onDone: () => Promise<void> }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const supported = useSyncExternalStore(() => () => {}, browserSupportsWebAuthn, () => true);

  async function run(work: () => Promise<void>) {
    setBusy(true);
    setError('');
    try {
      await work();
      await onDone();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div>
      <h1 className="display text-4xl sm:text-6xl">
        {again ? 'You were signed out' : 'Sign in with your finger or face'}
      </h1>
      <p className="mt-4 max-w-xl text-lg text-muted">
        {again
          ? 'We do this after 30 minutes without a click. Sign in with the same passkey and go on where you were.'
          : 'No password and no email. Your phone or computer makes a passkey: a key that only your fingerprint, face or PIN unlocks. So only you can open your return.'}
      </p>
      <Glass radius={40} className="mt-10 px-6 py-10 sm:px-10 sm:py-12">
        <Fingerprint className="size-12 text-pen" strokeWidth={1.4} aria-hidden />
        {supported ? (
          <div className="mt-7 flex flex-wrap gap-3">
            {!again && (
              <button type="button" className="btn btn-primary" disabled={busy} onClick={() => run(createPasskey)}>
                Create a passkey
              </button>
            )}
            <button type="button" className={`btn ${again ? 'btn-primary' : 'btn-quiet'}`} disabled={busy} onClick={() => run(signIn)}>
              {again ? 'Sign in' : 'I already have one'}
            </button>
          </div>
        ) : (
          <p className="mt-6 max-w-lg">
            This browser cannot make a passkey. Update it, or open this page in Chrome, Safari, Edge
            or Firefox.
          </p>
        )}
        {error && <p role="alert" className="mt-5 text-visa">{error}</p>}
        {!again && (
          <p className="mt-7 max-w-lg text-sm text-muted">
            Use your own device, not a shared one. If you lose the passkey, make a new one and add
            your papers again: we have no other way to know it is you.
          </p>
        )}
      </Glass>
    </div>
  );
}
