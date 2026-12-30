'use client';

import { useCallback, useEffect, useRef, useState } from 'react';

import { Glass } from '@/components/Glass';
import { Logo } from '@/components/Logo';
import {
  ACCESS_LOST,
  createDraft,
  deleteAccount,
  eraseFiling,
  InvalidAnswers,
  NeedsReview,
  signOut,
  submit,
  whoAmI,
  type Documents,
  type Draft,
  type Filing,
  type Intake,
  type Me,
} from '@/lib/filing';
import { ConsentStep } from './Consent';
import { DetailsStep } from './Details';
import { ResultsStep } from './Results';
import { SignInStep } from './SignIn';
import { UploadStep, type Upload } from './Upload';

const STEPS = ['Documents', 'Details', 'Forms'] as const;
const IDLE_MS = 30 * 60_000; // the engine ends its session after the same time

/** Locks the page when nobody touches it, and keeps the session alive while somebody does. */
function useIdleLock(active: boolean, ping: () => void, lock: () => void) {
  const latest = useRef({ ping, lock });
  useEffect(() => {
    latest.current = { ping, lock };
  });
  useEffect(() => {
    if (!active) return;
    let touched = Date.now();
    let pinged = touched;
    const touch = () => {
      touched = Date.now();
    };
    const timer = setInterval(() => {
      if (Date.now() - touched > IDLE_MS) latest.current.lock();
      else if (touched > pinged && Date.now() - pinged > IDLE_MS / 6) {
        pinged = Date.now();
        latest.current.ping();
      }
    }, 20_000);
    window.addEventListener('pointerdown', touch);
    window.addEventListener('keydown', touch);
    return () => {
      clearInterval(timer);
      window.removeEventListener('pointerdown', touch);
      window.removeEventListener('keydown', touch);
    };
  }, [active]);
}

/** The whole filing, kept in memory only: closing the tab forgets it. */
export function FilingApp() {
  // undefined: not known yet. null: nobody. The answers stay in memory while a filer
  // signs in again, and are dropped when it is another one.
  const [me, setMe] = useState<Me | null>();
  const [owner, setOwner] = useState('');
  const [step, setStep] = useState<0 | 1 | 2>(0);
  const [uploads, setUploads] = useState<Upload[]>([]);
  const [draft, setDraft] = useState<Draft | null>(null);
  const [draftedFrom, setDraftedFrom] = useState('');
  const [intake, setIntake] = useState<Intake>({} as Intake);
  const [documents, setDocuments] = useState<Documents>({});
  const [answered, setAnswered] = useState<ReadonlySet<string>>(new Set());
  const [filing, setFiling] = useState<Filing | null>(null);
  const [reasons, setReasons] = useState<string[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  const clear = useCallback(() => {
    setUploads([]);
    setDraft(null);
    setDraftedFrom('');
    setIntake({} as Intake);
    setDocuments({});
    setFiling(null);
    setReasons([]);
    setError('');
    setStep(0);
  }, []);

  const refresh = useCallback(async () => {
    const next = await whoAmI();
    setMe(next);
    if (!next) return;
    if (owner && owner !== next.account) clear();
    setOwner(next.account);
  }, [owner, clear]);

  useEffect(() => {
    if (me === undefined) refresh().catch(() => setMe(null));
  }, [me, refresh]);

  useEffect(() => {
    const check = () => void refresh().catch(() => {});
    window.addEventListener(ACCESS_LOST, check);
    return () => window.removeEventListener(ACCESS_LOST, check);
  }, [refresh]);

  useIdleLock(
    Boolean(me),
    () => void refresh().catch(() => {}),
    () => {
      setMe(null);
      signOut().catch(() => {});
    },
  );

  async function leave(work: () => Promise<void>) {
    try {
      await work();
    } catch (e) {
      setError((e as Error).message);
      return;
    }
    clear();
    setOwner('');
    setMe(null);
  }

  const ready = Boolean(me?.consent_signed_at);
  const signedIn = Boolean(me);
  useEffect(() => {
    window.scrollTo({ top: 0, behavior: 'instant' }); // each of these is a new screen
  }, [signedIn, ready]);

  const inProgress = uploads.length > 0;
  useEffect(() => {
    if (!inProgress) return;
    const warn = (e: BeforeUnloadEvent) => e.preventDefault();
    window.addEventListener('beforeunload', warn);
    return () => window.removeEventListener('beforeunload', warn);
  }, [inProgress]);

  function go(to: 0 | 1 | 2) {
    setStep(to);
    setError('');
    setReasons([]);
    window.scrollTo({ top: 0, behavior: 'instant' });
  }

  async function attempt(work: () => Promise<void>) {
    setBusy(true);
    setError('');
    try {
      await work();
    } catch (e) {
      if (e instanceof NeedsReview) setReasons(e.reasons);
      else if (e instanceof InvalidAnswers) {
        const named = e.problems.map(({ path, message }) => {
          const label = draft?.fields.find((f) => f.path === path)?.label;
          return label ? `${label}: ${message}` : message;
        });
        setError(named.join(' '));
      } else setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  const toDetails = () =>
    attempt(async () => {
      const read = uploads.filter((u) => u.result);
      const key = read.map((u) => u.id).join();
      if (!draft || key !== draftedFrom) {
        const next = await createDraft(read.map((u) => u.result!));
        setDraft(next);
        setDraftedFrom(key);
        setIntake(next.intake);
        setDocuments(next.documents);
        setAnswered(new Set());
      }
      go(1);
    });

  const toForms = (force = false) =>
    attempt(async () => {
      const next = await submit(intake, documents, force);
      if (filing) eraseFiling(filing.filing_id).catch(() => {}); // replaced; it would expire anyway
      setFiling(next);
      go(2);
    });

  function reset() {
    clear();
    go(0);
    refresh().catch(() => {});
  }

  const earlier = !uploads.length && !filing ? me?.filings?.[0] : undefined;

  return (
    <div className="min-h-dvh overflow-x-clip bg-white">
      <div className="fixed inset-x-0 top-3 z-40 flex justify-center px-3 sm:top-5">
        <Glass as="header" radius={28} blur={12} className="w-full max-w-3xl">
          <div className="flex h-14 items-center justify-between px-5">
            <Logo />
            <ol className="flex items-center gap-4 text-sm sm:gap-6 sm:text-[0.95rem]">
              {STEPS.map((name, i) => (
                <li
                  key={name}
                  aria-current={ready && i === step ? 'step' : undefined}
                  className={i === step ? 'font-semibold' : i < step ? 'max-sm:hidden text-pen' : 'max-sm:hidden text-muted'}
                >
                  {name}
                </li>
              ))}
            </ol>
          </div>
        </Glass>
      </div>

      <main className="mx-auto max-w-4xl px-4 pb-20 pt-30 sm:px-8 sm:pt-40">
        {me === null && <SignInStep again={Boolean(owner)} onDone={refresh} />}
        {me && !ready && <ConsentStep onDone={refresh} />}
        {/* Hidden, not removed, while a filer signs in again: uploads go on. */}
        <div hidden={!ready}>
          {step === 0 && (
            <>
              {earlier && (
                <div className="mb-12 flex flex-wrap items-center justify-between gap-4 rounded-[28px] bg-wash px-6 py-5">
                  <p>
                    <span className="font-medium">Your finished forms are still here.</span>{' '}
                    <span className="text-muted">
                      We delete them in {earlier.expires_in_hours} {earlier.expires_in_hours === 1 ? 'hour' : 'hours'}.
                    </span>
                  </p>
                  <button
                    type="button"
                    className="btn btn-primary px-5"
                    onClick={() => {
                      setFiling(earlier);
                      go(2);
                    }}
                  >
                    Open them
                  </button>
                </div>
              )}
              <UploadStep uploads={uploads} setUploads={setUploads} onContinue={toDetails} busy={busy} error={error} />
            </>
          )}
          {step === 1 && draft && (
            <DetailsStep
              draft={draft}
              intake={intake}
              setIntake={setIntake}
              documents={documents}
              setDocuments={setDocuments}
              answered={answered}
              setAnswered={setAnswered}
              onSubmit={() => toForms()}
              onBack={() => go(0)}
              busy={busy}
              error={error}
            />
          )}
          {step === 2 && filing && (
            <ResultsStep filing={filing} onEdit={draft ? () => go(1) : undefined} onErased={reset} />
          )}
          <AccountBar
            signedAt={me?.consent_signed_at}
            onSignOut={() => leave(signOut)}
            onDelete={() => leave(deleteAccount)}
          />
        </div>
      </main>

      {reasons.length > 0 && (
        <ReviewDialog
          reasons={reasons}
          busy={busy}
          onClose={() => setReasons([])}
          onAccept={() => {
            setReasons([]);
            toForms(true);
          }}
        />
      )}
    </div>
  );
}

function AccountBar({
  signedAt,
  onSignOut,
  onDelete,
}: {
  signedAt?: string | null;
  onSignOut: () => void;
  onDelete: () => void;
}) {
  const [confirming, setConfirming] = useState(false);
  const link = 'cursor-pointer underline decoration-line underline-offset-3 hover:decoration-current';
  return (
    <footer className="mt-20 flex flex-wrap gap-x-6 gap-y-2 border-t border-line pt-5 text-sm text-muted">
      {signedAt && (
        <p className="mr-auto">
          You let the AI service read your papers on{' '}
          {new Date(signedAt).toLocaleDateString('en-US', { dateStyle: 'long' })}.{' '}
          <a className={link} href="/api/consent/copy" download>Save a copy</a>
        </p>
      )}
      <button type="button" className={link} onClick={onSignOut}>Sign out</button>
      {confirming ? (
        <button type="button" className={`${link} text-visa`} onClick={onDelete} onBlur={() => setConfirming(false)} autoFocus>
          Yes, delete my account and forms
        </button>
      ) : (
        <button type="button" className={link} onClick={() => setConfirming(true)}>Delete my account</button>
      )}
    </footer>
  );
}

function ReviewDialog({
  reasons,
  busy,
  onClose,
  onAccept,
}: {
  reasons: string[];
  busy: boolean;
  onClose: () => void;
  onAccept: () => void;
}) {
  return (
    <dialog
      ref={(el) => {
        if (el && !el.open) el.showModal();
      }}
      onClose={onClose}
      aria-labelledby="review-title"
      className="m-auto w-[min(38rem,calc(100vw-2rem))] rounded-[36px] bg-transparent p-0 text-ink backdrop:bg-white/60 backdrop:backdrop-blur-md"
    >
      <Glass radius={36} className="px-6 py-8 sm:px-10">
        <h2 id="review-title" className="text-2xl font-semibold tracking-tight">
          Your return needs a second look
        </h2>
        <p className="mt-2 text-muted">
          We stopped because our rules do not fully cover this. Fix the answer if it is wrong, or
          have a tax professional check the forms before you mail them.
        </p>
        <ul className="mt-5 grid list-disc gap-3 pl-5 marker:text-pen">
          {reasons.map((r) => (
            <li key={r}>{r}</li>
          ))}
        </ul>
        <div className="mt-7 flex flex-wrap gap-2">
          <button type="button" className="btn btn-primary" onClick={onClose}>
            Go back
          </button>
          <button type="button" className="btn btn-quiet" onClick={onAccept} disabled={busy}>
            I will have it checked. Create the forms
          </button>
        </div>
      </Glass>
    </dialog>
  );
}
