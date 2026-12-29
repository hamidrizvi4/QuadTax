'use client';

import { useId } from 'react';
import { Plus, X } from 'lucide-react';

import {
  chosenIndex,
  getPath,
  isBlank,
  type DraftField,
  type Intake,
  type Stay,
} from '@/lib/filing';
import { COUNTRIES, STATES } from '@/lib/places';

export type Changes = Record<string, unknown>;

interface Props {
  field: DraftField;
  intake: Intake;
  /** False while a question still shows nothing, although the engine has a default. */
  answered: boolean;
  invalid?: boolean;
  /** compact: one row per value, for checking what was read. plain: label and control only. */
  look?: 'plain' | 'compact';
  onChange: (changes: Changes) => void;
}

export function Field({ field, intake, answered, invalid, look, onChange }: Props) {
  const compact = look === 'compact';
  const id = useId();
  const value = answered ? getPath(intake, field.path) : null;
  const filled = compact && field.source ? 'text-pen' : '';
  const isGroup = field.kind === 'yesno' || field.kind === 'choice' || field.kind === 'travel';
  const help = look === 'plain' ? '' : field.help;
  const describedBy = help || invalid ? `${id}-help` : undefined;

  const label = (
    <span className={compact ? 'text-[0.95rem] text-muted' : 'text-lg font-medium tracking-tight'}>
      {field.label}
      {!field.required && !look && <span className="font-normal text-muted"> (optional)</span>}
    </span>
  );
  const notes = (
    <span id={describedBy} className="block text-sm">
      {invalid && <span className="block text-visa">Please answer this one.</span>}
      {help && <span className="block text-muted">{help}</span>}
    </span>
  );
  const control = (
    <Control
      field={field}
      intake={intake}
      value={value}
      id={id}
      describedBy={describedBy}
      className={compact ? `field-ink ${filled}` : ''}
      onChange={onChange}
    />
  );

  if (compact && field.kind !== 'travel') {
    return (
      <div className="grid items-center gap-x-5 gap-y-1 border-t border-line py-1.5 max-sm:py-2.5 sm:grid-cols-[12.5rem_1fr_7rem]" data-path={field.path}>
        {isGroup ? <span id={`${id}-label`}>{label}</span> : <label htmlFor={id}>{label}</label>}
        <div>
          {control}
          {invalid && <span className="mt-1 block text-sm text-visa">Please fill this in.</span>}
        </div>
        <span className="hidden text-right text-sm text-muted sm:block">{field.source}</span>
      </div>
    );
  }
  if (isGroup) {
    return (
      <fieldset className="grid gap-2.5" data-path={field.path} aria-describedby={describedBy}>
        <legend className="contents">{label}</legend>
        {(help || invalid) && notes}
        {control}
      </fieldset>
    );
  }
  return (
    <div className="grid content-end gap-2" data-path={field.path}>
      <label htmlFor={id}>{label}</label>
      {(help || invalid) && notes}
      {control}
    </div>
  );
}

function Control({
  field,
  intake,
  value,
  id,
  describedBy,
  className,
  onChange,
}: {
  field: DraftField;
  intake: Intake;
  value: unknown;
  id: string;
  describedBy?: string;
  className: string;
  onChange: (changes: Changes) => void;
}) {
  const set = (v: unknown) => onChange({ [field.path]: v });
  const common = { id, 'aria-describedby': describedBy, className: `field ${className}` };
  const text = isBlank(value) ? '' : String(value);

  switch (field.kind) {
    case 'country':
      return (
        <select {...common} value={text} onChange={(e) => set(e.target.value)}>
          <option value="">Choose a country</option>
          {COUNTRIES.map((c) => (
            <option key={c.code} value={c.code}>{c.name}</option>
          ))}
        </select>
      );
    case 'state':
      return (
        <select {...common} value={text} onChange={(e) => set(e.target.value)}>
          <option value="">Choose a state</option>
          {STATES.map((s) => (
            <option key={s}>{s}</option>
          ))}
        </select>
      );
    case 'date':
      return <input {...common} type="date" value={text} onChange={(e) => set(e.target.value)} />;
    case 'number':
      return (
        <input {...common} type="number" inputMode="decimal" min={0} value={text}
          onChange={(e) => set(e.target.value === '' ? 0 : Number(e.target.value))} />
      );
    case 'year':
      return (
        <input {...common} type="text" inputMode="numeric" maxLength={4} placeholder="2023" value={text}
          onChange={(e) => {
            const digits = e.target.value.replace(/\D/g, '');
            set(digits ? Number(digits) : null);
          }} />
      );
    case 'tin':
      return (
        <input {...common} type="text" inputMode="numeric" autoComplete="off" placeholder="000-00-0000"
          value={formatTin(text)}
          onChange={(e) => set(e.target.value.replace(/\D/g, '').slice(0, 9))} />
      );
    case 'yesno':
      return (
        <Options
          name={id}
          options={[{ label: 'Yes' }, { label: 'No' }]}
          chosen={value === true ? 0 : value === false ? 1 : -1}
          onChoose={(i) => set(i === 0)}
        />
      );
    case 'choice':
      return (
        <Options
          name={id}
          options={field.choices ?? []}
          chosen={value === null ? -1 : chosenIndex(field, intake)}
          onChoose={(i) => onChange(field.choices![i].sets)}
        />
      );
    case 'travel':
      return <Travel stays={(value as Stay[] | null) ?? []} onChange={set} />;
    default:
      return <input {...common} type="text" value={text} onChange={(e) => set(e.target.value)} />;
  }
}

const formatTin = (v: string) =>
  [v.slice(0, 3), v.slice(3, 5), v.slice(5)].filter(Boolean).join('-');

function Options({
  name,
  options,
  chosen,
  onChoose,
}: {
  name: string;
  options: { label: string; hint?: string }[];
  chosen: number;
  onChoose: (index: number) => void;
}) {
  const wide = options.some((o) => o.hint);
  return (
    <div className={wide ? 'grid gap-2.5 sm:grid-cols-3' : 'flex flex-wrap gap-2'}>
      {options.map((option, i) => (
        <label
          key={option.label}
          className={`cursor-pointer transition-[box-shadow,background-color,transform] duration-150 active:scale-[0.98] has-focus-visible:outline-3 has-focus-visible:outline-pen/55 ${wide ? 'rounded-3xl p-4' : 'rounded-full px-5 py-2.5'} ${
            i === chosen
              ? 'bg-wash shadow-[inset_0_0_0_2px_var(--color-pen)]'
              : 'bg-white/75 shadow-[inset_0_0_0_1px_rgb(16_19_26/0.14)] hover:bg-white'
          }`}
        >
          <input type="radio" name={name} checked={i === chosen} onChange={() => onChoose(i)} className="sr-only" />
          <span className="block font-medium">{option.label}</span>
          {option.hint && <span className="mt-1 block text-sm text-muted">{option.hint}</span>}
        </label>
      ))}
    </div>
  );
}

function Travel({ stays, onChange }: { stays: Stay[]; onChange: (stays: Stay[]) => void }) {
  const edit = (i: number, change: Partial<Stay>) =>
    onChange(stays.map((s, j) => (i === j ? { ...s, ...change } : s)));
  return (
    <div className="grid gap-2">
      {stays.map((stay, i) => (
        <div key={i} className="grid grid-cols-[minmax(0,1fr)_minmax(0,1fr)_2.5rem] items-end gap-2">
          <label className="grid gap-1 text-sm text-muted">
            Entered the US
            <input type="date" className="field min-h-10 py-1.5 text-pen max-sm:px-2.5" value={stay.entry_date ?? ''}
              onChange={(e) => edit(i, { entry_date: e.target.value })} />
          </label>
          <label className="grid gap-1 text-sm text-muted">
            Left the US
            <input type="date" className="field min-h-10 py-1.5 text-pen max-sm:px-2.5" value={stay.exit_date ?? ''}
              onChange={(e) => edit(i, { exit_date: e.target.value || null })} />
          </label>
          <button type="button" aria-label="Remove this trip" onClick={() => onChange(stays.filter((_, j) => j !== i))}
            className="grid size-10 cursor-pointer place-items-center rounded-full text-muted transition-colors hover:bg-ink/5 hover:text-ink">
            <X className="size-4" />
          </button>
        </div>
      ))}
      <p className="text-sm text-muted">Still here? Leave “Left the US” empty on the last trip.</p>
      <button type="button" className="btn btn-quiet min-h-10 w-fit px-4 text-sm"
        onClick={() => onChange([...stays, { entry_date: '', exit_date: null }])}>
        <Plus className="size-4" /> Add a trip
      </button>
    </div>
  );
}
