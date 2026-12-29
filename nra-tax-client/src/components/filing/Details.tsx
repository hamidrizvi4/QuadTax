'use client';

import { useMemo, useRef, useState } from 'react';
import { CircleAlert, Loader2 } from 'lucide-react';

import { Glass } from '@/components/Glass';
import {
  getPath,
  isBlank,
  isShown,
  setPath,
  type Documents,
  type Draft,
  type DraftField,
  type Intake,
} from '@/lib/filing';
import { Field, type Changes } from './Field';
import { TaxNumbers } from './TaxNumbers';

/** Where each field belongs on the page. Decided once per draft so nothing jumps while typing. */
function arrange(draft: Draft) {
  const statements = new Set(draft.statements.map((s) => s.path));
  const parents = (f: DraftField) => Object.keys(f.show_if ?? {});
  const asked = new Set(draft.fields.filter((f) => f.needs_answer).map((f) => f.path));
  // A question that depends on an empty value: let the filer supply that value instead.
  for (const f of draft.fields) {
    if (!asked.has(f.path)) continue;
    for (const path of parents(f)) {
      if (isBlank(getPath(draft.intake, path)) && draft.fields.some((x) => x.path === path)) {
        asked.add(path);
      }
    }
  }
  const askedGroups = new Set(
    draft.fields.filter((f) => asked.has(f.path) && isShown(f, draft.intake)).map((f) => f.group),
  );
  const optionalGroups = new Set(
    draft.fields
      .map((f) => f.group)
      .filter((g) => draft.fields.every((f) => f.group !== g || (!f.required && !f.source && !asked.has(f.path)))),
  );

  const underStatement: DraftField[] = [];
  const questions: DraftField[] = [];
  const optional: DraftField[] = [];
  const review: DraftField[] = [];
  for (const f of draft.fields) {
    const blank = isBlank(getPath(draft.intake, f.path)) && !f.source;
    if (parents(f).some((p) => statements.has(p))) underStatement.push(f);
    else if (asked.has(f.path) || parents(f).some((p) => asked.has(p))) questions.push(f);
    else if (optionalGroups.has(f.group)) optional.push(f);
    else if (blank && askedGroups.has(f.group)) questions.push(f);
    else review.push(f);
  }
  return { underStatement, questions, optional, review };
}

const groupsOf = (fields: DraftField[]) => [...new Set(fields.map((f) => f.group))];

export function DetailsStep({
  draft,
  intake,
  setIntake,
  documents,
  setDocuments,
  answered,
  setAnswered,
  onSubmit,
  onBack,
  busy,
  error,
}: {
  draft: Draft;
  intake: Intake;
  setIntake: React.Dispatch<React.SetStateAction<Intake>>;
  documents: Documents;
  setDocuments: (d: Documents) => void;
  answered: ReadonlySet<string>;
  setAnswered: React.Dispatch<React.SetStateAction<ReadonlySet<string>>>;
  onSubmit: () => void;
  onBack: () => void;
  busy: boolean;
  error: string;
}) {
  const page = useRef<HTMLDivElement>(null);
  const [checked, setChecked] = useState(false);
  const { underStatement, questions, optional, review } = useMemo(() => arrange(draft), [draft]);

  const isAnswered = (f: DraftField) => !f.needs_answer || answered.has(f.path);
  const isInvalid = (f: DraftField) => {
    if (!isShown(f, intake)) return false;
    const value = getPath(intake, f.path);
    if (f.kind === 'tin' && !isBlank(value) && String(value).length !== 9) return true;
    if (!f.required) return false;
    if (!isAnswered(f) || isBlank(value)) return true;
    if (f.kind === 'travel') return (value as { entry_date: string }[]).some((s) => !s.entry_date);
    return f.kind === 'number' && f.needs_answer && value === 0;
  };
  const open = draft.fields.filter(isInvalid);

  function change(field: DraftField, changes: Changes) {
    setIntake((old) => Object.entries(changes).reduce((acc, [p, v]) => setPath(acc, p, v), old));
    setAnswered((old) => new Set([...old, field.path]));
  }

  function submit() {
    if (!open.length) return onSubmit();
    setChecked(true);
    const first = page.current?.querySelector<HTMLElement>(`[data-path="${open[0].path}"]`);
    first?.scrollIntoView({ block: 'center' });
    first?.querySelector<HTMLElement>('input, select')?.focus({ preventScroll: true });
  }

  const render = (f: DraftField, look?: 'plain' | 'compact') =>
    isShown(f, intake) && (
      <Field
        key={f.path}
        field={f}
        intake={intake}
        look={look}
        answered={isAnswered(f)}
        invalid={checked && isInvalid(f)}
        onChange={(changes) => change(f, changes)}
      />
    );

  return (
    <div ref={page}>
      <h1 className="display text-4xl sm:text-6xl">
        {questions.length ? 'What your papers don’t say' : 'Check your details'}
      </h1>
      <p className="mt-4 max-w-xl text-lg text-muted">
        We filled in everything we could read. Answer these, check the rest below, and your forms
        are done.
      </p>

      {draft.warnings?.map((w) => (
        <p key={w} className="mt-5 flex gap-3 rounded-3xl bg-wash px-5 py-4">
          <CircleAlert className="mt-0.5 size-5 shrink-0 text-pen" aria-hidden /> {w}
        </p>
      ))}

      {questions.length > 0 && (
        <Glass as="section" radius={40} className="mt-9 px-5 py-7 sm:px-10 sm:py-10">
          <div className="grid gap-11">
            {groupsOf(questions.filter((f) => isShown(f, intake))).map((group) => (
              <div key={group} className="grid gap-6">
                <h2 className="text-sm font-medium text-muted">{group}</h2>
                <div className="grid gap-7 sm:grid-cols-2 [&>fieldset]:sm:col-span-2">
                  {questions.filter((f) => f.group === group).map((f) => render(f))}
                </div>
              </div>
            ))}
          </div>
        </Glass>
      )}

      <Glass as="section" radius={40} className="mt-6 px-5 py-7 sm:px-10 sm:py-9">
        <h2 className="text-2xl font-semibold tracking-tight">Is any of this true for you?</h2>
        <p className="mt-1 text-muted">Most people check nothing here. The forms ask anyway.</p>
        <ul className="mt-5 grid gap-x-8 sm:grid-cols-2">
          {draft.statements.map((s) => {
            const extra = underStatement.filter((f) => (s.path in (f.show_if ?? {})) && isShown(f, intake));
            return (
              <li key={s.path} className={extra.length ? 'sm:col-span-2' : ''}>
                <label className="flex cursor-pointer items-start gap-3 py-2.5">
                  <input
                    type="checkbox"
                    className="mt-0.5 size-5 shrink-0 cursor-pointer accent-pen"
                    checked={getPath(intake, s.path) === true}
                    onChange={(e) => setIntake((old) => setPath(old, s.path, e.target.checked))}
                  />
                  {s.label}
                </label>
                {extra.length > 0 && (
                  <div className="enter mb-4 ml-8 mt-2 grid gap-5 sm:grid-cols-2">{extra.map((f) => render(f))}</div>
                )}
              </li>
            );
          })}
        </ul>
      </Glass>

      {optional.length > 0 && (
        <Glass as="section" radius={40} className="mt-6 px-5 py-7 sm:px-10 sm:py-9">
          <h2 className="text-2xl font-semibold tracking-tight">{optional[0].group}</h2>
          <p className="mt-1 text-muted">Optional. Without it you get a check in the mail.</p>
          <div className="mt-5 grid gap-5 sm:grid-cols-2">{optional.map((f) => render(f, 'plain'))}</div>
        </Glass>
      )}

      <section className="mt-16">
        <h2 className="text-3xl font-semibold tracking-tight">Check what we read</h2>
        <p className="mt-2 max-w-xl text-muted">
          <span className="text-pen">Blue</span> came from your papers. Compare the amounts with
          the paper and fix anything that is off.
        </p>
        <TaxNumbers documents={documents} onChange={setDocuments} />
        {groupsOf(review).map((group) => (
          <div key={group} className="mt-9">
            <h3 className="pb-2 text-lg font-semibold tracking-tight">{group}</h3>
            {review.filter((f) => f.group === group).map((f) => render(f, 'compact'))}
          </div>
        ))}
      </section>

      <div className="sticky bottom-4 z-30 mt-12 sm:bottom-6">
        <Glass radius={34} blur={12}>
          <div className="flex items-center justify-between gap-3 p-2">
            <button type="button" className="btn btn-quiet px-5" onClick={onBack}>
              Back
            </button>
            <p className="hidden text-muted sm:block" aria-live="polite">
              {open.length ? `${open.length} ${open.length === 1 ? 'answer' : 'answers'} left` : 'All answered'}
            </p>
            <button type="button" className="btn btn-primary" onClick={submit} disabled={busy}>
              {busy && <Loader2 className="size-4 animate-spin [animation-duration:700ms]" aria-hidden />}
              {busy ? 'Filling in your forms' : 'Create my forms'}
            </button>
          </div>
          {error && <p role="alert" className="px-6 pb-4 text-visa">{error}</p>}
        </Glass>
      </div>
    </div>
  );
}
