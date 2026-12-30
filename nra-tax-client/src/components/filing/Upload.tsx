'use client';

import { useEffect, useRef, useState } from 'react';
import { Check, CircleAlert, FileText, Loader2, X } from 'lucide-react';

import { Glass } from '@/components/Glass';
import { readDocument, TryLater, type Documents } from '@/lib/filing';
import { shrink } from '@/lib/shrink';

export interface Upload {
  id: number;
  file: File;
  result?: Documents;
  error?: string;
  canRetry?: boolean;
}

type Kind = 'passport' | 'i94' | 'school' | 'w2' | '1042s';

const PAPERS: { kind: Kind; name: string; why: React.ReactNode }[] = [
  { kind: 'passport', name: 'Passport', why: 'Your name, birth date and passport number. The photo page.' },
  {
    kind: 'i94',
    name: 'I-94 and travel history',
    why: (
      <>
        Your visa and days in the US. Print both pages at{' '}
        <a className="underline decoration-line underline-offset-3 hover:decoration-current" href="https://i94.cbp.dhs.gov" target="_blank" rel="noreferrer">
          i94.cbp.dhs.gov
        </a>
        .
      </>
    ),
  },
  { kind: 'school', name: 'I-20 or DS-2019', why: 'Your school and adviser, for Form 8843.' },
  { kind: 'w2', name: 'W-2', why: 'Wages. One from each employer. None if you did not work.' },
  { kind: '1042s', name: '1042-S', why: 'Scholarships and treaty income. Not everyone gets one.' },
];

const SLOTS = 6; // files read at the same time
let running = 0;
const queue: (() => void)[] = [];
async function inSlot<T>(work: () => Promise<T>): Promise<T> {
  if (running >= SLOTS) await new Promise<void>((go) => queue.push(go));
  running++;
  try {
    return await work();
  } finally {
    running--;
    queue.shift()?.();
  }
}

let nextId = 1;

export function UploadStep({
  uploads,
  setUploads,
  onContinue,
  busy,
  error,
}: {
  uploads: Upload[];
  setUploads: React.Dispatch<React.SetStateAction<Upload[]>>;
  onContinue: () => void;
  busy: boolean;
  error: string;
}) {
  const input = useRef<HTMLInputElement>(null);
  const [dragging, setDragging] = useState(false);

  const update = (next: Upload) =>
    setUploads((list) => list.map((u) => (u.id === next.id ? next : u)));

  async function read({ id, file }: Upload) {
    update({ id, file });
    try {
      if (file.size > 40_000_000) throw new Error('This file is too large. The limit is 15 MB.');
      update({ id, file, result: await inSlot(async () => readDocument(await shrink(file))) });
    } catch (e) {
      update({ id, file, error: (e as Error).message, canRetry: e instanceof TryLater });
    }
  }

  function add(files: File[]) {
    const items = files.map((file) => ({ id: nextId++, file }));
    setUploads((list) => [...list, ...items]);
    items.forEach(read);
  }

  // Dropping anywhere on the page works; missing the target should not open the PDF.
  const addRef = useRef(add);
  useEffect(() => {
    addRef.current = add;
  });
  useEffect(() => {
    let depth = 0;
    const enter = (e: DragEvent) => {
      if (!e.dataTransfer?.types.includes('Files')) return;
      depth++;
      setDragging(true);
    };
    const leave = () => {
      depth = Math.max(0, depth - 1);
      if (!depth) setDragging(false);
    };
    const over = (e: DragEvent) => e.preventDefault();
    const drop = (e: DragEvent) => {
      e.preventDefault();
      depth = 0;
      setDragging(false);
      const files = [...(e.dataTransfer?.files ?? [])];
      if (files.length) addRef.current(files);
    };
    window.addEventListener('dragenter', enter);
    window.addEventListener('dragleave', leave);
    window.addEventListener('dragover', over);
    window.addEventListener('drop', drop);
    return () => {
      window.removeEventListener('dragenter', enter);
      window.removeEventListener('dragleave', leave);
      window.removeEventListener('dragover', over);
      window.removeEventListener('drop', drop);
    };
  }, []);

  const found = new Set(
    uploads.flatMap((u) => u.result?.files ?? []).filter((f) => f.status === 'ok' || f.status === 'check').map((f) => f.doc_type),
  );
  const reading = uploads.filter((u) => !u.result && !u.error).length;

  return (
    <div>
      <h1 className="display text-4xl sm:text-6xl">Add your papers</h1>
      <p className="mt-4 max-w-xl text-lg text-muted">
        All at once, photos or PDFs. We work out which is which and copy what is on them.
      </p>

      <div className="relative mt-4 pt-36 sm:pt-48">
        <Fan found={found} dragging={dragging} />
        <Glass radius={40}>
          <div
            className={`flex flex-col items-center px-6 text-center transition-[padding] duration-300 ${uploads.length ? 'py-9' : 'py-16 sm:py-20'}`}
          >
            <p className="text-2xl font-semibold tracking-tight">
              {dragging ? 'Let go to add them' : 'Drop files here'}
            </p>
            <button type="button" className="btn btn-primary mt-5" onClick={() => input.current?.click()}>
              Choose files
            </button>
            <p className="mt-4 text-sm text-muted">PDF, JPG or PNG, up to 15 MB each</p>
            <input
              ref={input}
              type="file"
              multiple
              hidden
              accept="application/pdf,image/jpeg,image/png,image/webp"
              onChange={(e) => {
                add([...(e.target.files ?? [])]);
                e.target.value = '';
              }}
            />
          </div>
          {uploads.length > 0 && (
            <ul className="border-t border-line px-3 py-3 sm:px-5" aria-live="polite">
              {uploads.map((u) => (
                <UploadRow key={u.id} upload={u} hideNote={hasTravelHistory(u, uploads)} onRetry={() => read(u)} onRemove={() => setUploads((l) => l.filter((x) => x.id !== u.id))} />
              ))}
            </ul>
          )}
        </Glass>
      </div>

      <div className="mt-6 flex flex-wrap items-center justify-between gap-4">
        <p className="max-w-md text-sm text-muted">
          We read your files on our server and do not save them. Only their text goes to an AI
          provider that must not store it. Finished forms are deleted after 24 hours.
        </p>
        <button
          type="button"
          className="btn btn-primary min-w-40"
          disabled={!uploads.some((u) => u.result) || reading > 0 || busy}
          onClick={onContinue}
        >
          {reading > 0 ? `Reading ${reading} ${reading === 1 ? 'file' : 'files'}` : 'Continue'}
        </button>
      </div>
      {error && <p role="alert" className="mt-3 text-visa sm:text-right">{error}</p>}

      <h2 className="mt-16 text-xl font-semibold tracking-tight">What to look for</h2>
      <p className="mt-1 text-muted">Missing one? Add what you have. We ask for the rest.</p>
      <ul className="mt-5 grid gap-x-10 sm:grid-cols-2">
        {PAPERS.map((p) => (
          <li key={p.kind} className="flex gap-3.5 border-t border-line py-4">
            <span
              className={`mt-0.5 grid size-6 shrink-0 place-items-center rounded-full transition-colors duration-300 ${found.has(p.kind) ? 'bg-pen text-white' : 'shadow-[inset_0_0_0_1.5px_var(--color-line)]'}`}
            >
              {found.has(p.kind) && <Check className="size-3.5" strokeWidth={3} aria-label="Added" />}
            </span>
            <div>
              <p className="font-medium">{p.name}</p>
              <p className="text-[0.95rem] text-muted">{p.why}</p>
            </div>
          </li>
        ))}
      </ul>
    </div>
  );
}

/** The "latest entry only" remark is settled once the travel history is there too. */
const hasTravelHistory = (upload: Upload, all: Upload[]) =>
  upload.result?.files?.[0]?.doc_type === 'i94' &&
  all.some((u) => u !== upload && u.result?.i94?.travel_events?.length);

function UploadRow({
  upload,
  hideNote,
  onRetry,
  onRemove,
}: {
  upload: Upload;
  hideNote?: boolean;
  onRetry: () => void;
  onRemove: () => void;
}) {
  const file = upload.result?.files?.[0];
  const failed = upload.error || file?.status === 'failed';
  const warn = !hideNote && file?.status === 'check' || file?.status === 'ignored';
  const note = hideNote ? '' : (upload.error ?? file?.messages?.join(' '));
  return (
    <li className="enter flex items-start gap-3 rounded-2xl px-2 py-2.5">
      <span className="mt-0.5 grid size-6 shrink-0 place-items-center">
        {!upload.result && !upload.error ? (
          <Loader2 className="size-5 animate-spin text-pen [animation-duration:700ms]" aria-hidden />
        ) : failed ? (
          <CircleAlert className="size-5 text-visa" aria-hidden />
        ) : warn ? (
          <FileText className="size-5 text-muted" aria-hidden />
        ) : (
          <Check className="size-5 text-pen" strokeWidth={2.6} aria-hidden />
        )}
      </span>
      <div className="min-w-0 flex-1">
        <p className="flex flex-wrap gap-x-2">
          <span className="font-medium">{file?.label || (failed ? 'Not read' : 'Reading')}</span>
          <span className="truncate text-muted">{upload.file.name}</span>
        </p>
        {note && <p className={`text-sm ${failed ? 'text-visa' : 'text-muted'}`}>{note}</p>}
      </div>
      {upload.canRetry && (
        <button type="button" className="btn btn-quiet min-h-9 px-4 text-sm" onClick={onRetry}>
          Try again
        </button>
      )}
      <button
        type="button"
        onClick={onRemove}
        aria-label={`Remove ${upload.file.name}`}
        className="grid size-8 shrink-0 cursor-pointer place-items-center rounded-full text-muted transition-colors hover:bg-ink/5 hover:text-ink"
      >
        <X className="size-4" />
      </button>
    </li>
  );
}

const POSE = [
  { x: -2, y: 14, r: -9 },
  { x: -1, y: 4, r: -4 },
  { x: 0, y: 0, r: 1 },
  { x: 1, y: 5, r: 5 },
  { x: 2, y: 16, r: 10 },
];

/** The five papers, half behind the glass. Each one inks in when it has been read. */
function Fan({ found, dragging }: { found: Set<string>; dragging: boolean }) {
  return (
    <div aria-hidden className="pointer-events-none absolute inset-x-0 top-6 flex justify-center sm:top-8">
      {PAPERS.map((p, i) => {
        const { x, y, r } = POSE[i];
        const has = found.has(p.kind);
        return (
          <div
            key={p.kind}
            className="absolute w-28 transition-transform duration-500 ease-out sm:w-40"
            style={{
              transform: `translate(${x * 74}%, ${y + (dragging ? -14 : 0) + (has ? -8 : 0)}px) rotate(${r}deg)`,
            }}
          >
            <Paper kind={p.kind} has={has} />
          </div>
        );
      })}
    </div>
  );
}

const TITLES: Record<Kind, string> = {
  passport: 'PASSPORT',
  i94: 'I-94',
  school: 'I-20',
  w2: 'W-2',
  '1042s': '1042-S',
};

function Paper({ kind, has }: { kind: Kind; has: boolean }) {
  if (kind === 'passport') {
    return (
      <div className="mx-auto flex aspect-[1/1.4] w-[82%] flex-col items-center rounded-r-xl rounded-l-[4px] bg-[linear-gradient(100deg,#4a0f1b,#74202f_12%,#651a28)] pt-5 text-[#e2bf7c] shadow-[0_18px_36px_-16px_rgb(16_19_26/0.5)] sm:pt-8">
        <span className="text-[0.55rem] font-semibold tracking-[0.18em] sm:text-xs">PASSPORT</span>
        <svg viewBox="0 0 48 48" className="mt-3 w-10 sm:mt-5 sm:w-14" fill="none" stroke="currentColor" strokeWidth="1.4">
          <circle cx="24" cy="24" r="19" />
          <ellipse cx="24" cy="24" rx="8.5" ry="19" />
          <path d="M5 24h38M8 14.5h32M8 33.5h32" />
        </svg>
      </div>
    );
  }
  const line = has ? 'bg-pen' : 'bg-ink/15';
  const rows = kind === 'w2' || kind === '1042s' ? 6 : 9;
  return (
    <div className="aspect-[1/1.3] rounded-[5px] bg-white p-3 shadow-[0_0_0_0.5px_rgb(16_19_26/0.12),0_18px_36px_-18px_rgb(16_19_26/0.4)] sm:p-4">
      <p className="text-[0.7rem] font-bold tracking-tight sm:text-base">{TITLES[kind]}</p>
      <div className={`mt-2 grid gap-1.5 sm:mt-3 sm:gap-2 ${rows === 6 ? 'grid-cols-2' : ''}`}>
        {Array.from({ length: rows }, (_, i) =>
          rows === 6 ? (
            <div key={i} className="flex h-5 items-end rounded-[3px] p-1 shadow-[inset_0_0_0_0.5px_rgb(16_19_26/0.25)] sm:h-8">
              <span className={`h-0.75 rounded-full transition-colors duration-500 sm:h-1 ${line}`} style={{ width: `${45 + ((i * 37) % 50)}%` }} />
            </div>
          ) : (
            <span key={i} className={`h-0.75 rounded-full transition-colors duration-500 sm:h-1 ${line}`} style={{ width: `${40 + ((i * 29) % 58)}%` }} />
          ),
        )}
      </div>
    </div>
  );
}
