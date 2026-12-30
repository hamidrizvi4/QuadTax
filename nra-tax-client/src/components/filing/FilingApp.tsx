'use client';

import { useEffect, useState } from 'react';

import { Glass } from '@/components/Glass';
import { Logo } from '@/components/Logo';
import {
  createDraft,
  eraseFiling,
  InvalidAnswers,
  NeedsReview,
  submit,
  type Documents,
  type Draft,
  type Filing,
  type Intake,
} from '@/lib/filing';
import { DetailsStep } from './Details';
import { ResultsStep } from './Results';
import { UploadStep, type Upload } from './Upload';

const STEPS = ['Documents', 'Details', 'Forms'] as const;

/** The whole filing, kept in memory only: closing the tab forgets it. */
export function FilingApp() {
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
    setUploads([]);
    setDraft(null);
    setDraftedFrom('');
    setFiling(null);
    go(0);
  }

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
                  aria-current={i === step ? 'step' : undefined}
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
        {step === 0 && (
          <UploadStep uploads={uploads} setUploads={setUploads} onContinue={toDetails} busy={busy} error={error} />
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
        {step === 2 && filing && <ResultsStep filing={filing} onEdit={() => go(1)} onErased={reset} />}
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
