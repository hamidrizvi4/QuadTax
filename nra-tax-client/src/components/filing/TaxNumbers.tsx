'use client';

import type { Documents } from '@/lib/filing';

/** The boxes that decide the tax, numbered as printed, so they can be compared with the paper. */
const SETS = [
  {
    key: 'w2s',
    title: 'W-2',
    from: 'employer_name',
    boxes: [
      ['box_1_wages', '1', 'Wages'],
      ['box_2_fed_withholding', '2', 'Federal tax withheld'],
      ['box_4_ss_withheld', '4', 'Social Security tax'],
      ['box_6_medicare_withheld', '6', 'Medicare tax'],
      ['box_16_state_wages', '16', 'State wages'],
      ['box_17_state_income_tax', '17', 'State tax'],
      ['box_19_local_income_tax', '19', 'Local tax'],
    ],
  },
  {
    key: 'form_1042s',
    title: '1042-S',
    from: 'withholding_agent_name',
    boxes: [
      ['income_code', '1', 'Income code'],
      ['gross_income', '2', 'Gross income'],
      ['fed_withheld', '7a', 'Federal tax withheld'],
      ['total_withholding_credit', '10', 'Total withholding credit'],
      ['state_tax_withheld', '17a', 'State tax withheld'],
    ],
  },
  {
    key: 'form_1099s',
    title: '1099',
    from: 'payer_name',
    boxes: [
      ['gross_amount', '', 'Income'],
      ['fed_withholding', '4', 'Federal tax withheld'],
    ],
  },
] as const;

/** Boxes 16, 17 and 19 of a W-2 that has another line for a second state. */
const STATE_BOXES = [
  ['wages', '16', 'wages'],
  ['tax', '17', 'tax'],
  ['local_tax', '19', 'local tax'],
] as const;

type Form = Record<string, unknown>;

export function TaxNumbers({
  documents,
  onChange,
}: {
  documents: Documents;
  onChange: (d: Documents) => void;
}) {
  return (
    <div className="mt-6 grid gap-4">
      {SETS.flatMap(({ key, title, from, boxes }) =>
        ((documents[key] ?? []) as Form[]).map((form, index) => {
          const states = (form.more_states ?? []) as Form[];
          const change = (part: Form) => {
            const forms = [...((documents[key] ?? []) as Form[])];
            forms[index] = { ...form, ...part };
            onChange({ ...documents, [key]: forms });
          };
          return (
          <fieldset key={`${key}${index}`} className="rounded-[28px] p-5 shadow-[inset_0_0_0_1px_var(--color-line)] sm:p-6">
            <legend className="float-left mb-4 w-full">
              <span className="text-lg font-semibold tracking-tight">{title}</span>{' '}
              <span className="text-muted">{String(form[from] ?? '')}</span>
            </legend>
            <div className="clear-both grid grid-cols-2 gap-x-4 gap-y-4 sm:grid-cols-4">
              {boxes.map(([field, box, label]) => (
                <Amount
                  key={field}
                  box={box}
                  label={label}
                  whole={field === 'income_code'}
                  value={form[field]}
                  onChange={(value) => change({ [field]: value })}
                />
              ))}
              {states.flatMap((line, n) =>
                STATE_BOXES.map(([field, box, label]) => (
                  <Amount
                    key={`${n}${field}`}
                    box={box}
                    label={`${String(line.state || 'Second state')} ${label}`}
                    value={line[field]}
                    onChange={(value) =>
                      change({ more_states: states.map((s, k) => (k === n ? { ...s, [field]: value } : s)) })
                    }
                  />
                )),
              )}
            </div>
          </fieldset>
          );
        }),
      )}
    </div>
  );
}

function Amount({
  box,
  label,
  value,
  whole = false,
  onChange,
}: {
  box: string;
  label: string;
  value: unknown;
  whole?: boolean;
  onChange: (value: number) => void;
}) {
  return (
    <label className="grid content-between gap-1 text-sm text-muted">
      <span>
        {box && <b className="font-semibold text-ink">{box}</b>} {label}
      </span>
      <input
        type="number"
        step={whole ? 1 : 0.01}
        min={0}
        inputMode="decimal"
        className="field min-h-10 py-1.5 text-base text-pen"
        value={String(value ?? 0)}
        onChange={(e) => onChange(Number(e.target.value))}
      />
    </label>
  );
}
