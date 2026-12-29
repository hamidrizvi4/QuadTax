import type { components } from '@/lib/api-types';

type Schemas = components['schemas'];
export type Documents = Schemas['OcrResult'];
export type Draft = Schemas['Draft'];
export type DraftField = Schemas['DraftField'];
export type Intake = Schemas['IntakePayload'];
export type Packet = Schemas['Packet'];
export type Filing = Schemas['TaxProcessResponse'];
export type Stay = Schemas['IntakeStay'];

export const TAX_YEAR = 2025;

// ── Engine calls ─────────────────────────────────────────────────────────

/** The engine stopped on purpose: this return needs a person. */
export class NeedsReview extends Error {
  constructor(public reasons: string[]) {
    super('This return needs a tax professional.');
  }
}

async function call<T>(path: string, init: RequestInit): Promise<T> {
  let res: Response;
  try {
    res = await fetch(path, init);
  } catch {
    throw new Error('No connection. Check your internet and try again.');
  }
  if (res.ok) return res.status === 204 ? (undefined as T) : res.json();

  const detail = (await res.json().catch(() => null))?.detail;
  if (detail?.error === 'human_review_required') throw new NeedsReview(detail.reasons);
  if (detail?.error === 'missing_information') {
    const labels = detail.fields.map((f: { label: string }) => f.label).join(', ');
    throw new Error(`Still missing: ${labels}.`);
  }
  if (res.status === 429) throw new Error('Too many requests. Wait a minute, then try again.');
  if (Array.isArray(detail)) {
    // Pydantic: [{loc: [...], msg: "Value error, …"}]
    throw new Error(
      detail.map((d: { msg: string }) => d.msg.replace(/^Value error, /, '')).join(' '),
    );
  }
  throw new Error(typeof detail === 'string' ? detail : 'Something went wrong. Try again.');
}

const post = <T>(path: string, body: unknown) =>
  call<T>(path, {
    method: 'POST',
    headers: { 'content-type': 'application/json' },
    body: JSON.stringify(body),
  });

export function readDocument(file: File): Promise<Documents> {
  const form = new FormData();
  form.append('file', file);
  form.append('tax_year', String(TAX_YEAR));
  return call('/api/ocr', { method: 'POST', body: form });
}

export const createDraft = (documents: Documents[]) =>
  post<Draft>('/api/draft', { documents, tax_year: TAX_YEAR });

export const submit = (intake: Intake, documents: Documents, force_assembly: boolean) =>
  post<Filing>('/api/submit', { intake, documents, force_assembly });

export const eraseFiling = (id: string) => call<void>(`/api/filings/${id}`, { method: 'DELETE' });

export const packetUrl = (id: string, packet: string) => `/api/filings/${id}/packets/${packet}`;

// ── Dotted paths into the intake ("identity.last_name") ──────────────────

type Tree = { [key: string]: unknown };

export function getPath(root: unknown, path: string): unknown {
  return path.split('.').reduce<unknown>((node, key) => (node as Tree | null)?.[key], root);
}

export function setPath<T>(root: T, path: string, value: unknown): T {
  const [key, ...rest] = path.split('.');
  const node = root as Tree;
  return {
    ...node,
    [key]: rest.length ? setPath(node[key] ?? {}, rest.join('.'), value) : value,
  } as T;
}

export const isBlank = (value: unknown) =>
  value === null || value === undefined || value === '' ||
  (Array.isArray(value) && value.length === 0);

export function isShown(field: DraftField, intake: Intake): boolean {
  return Object.entries(field.show_if ?? {}).every(([path, allowed]) =>
    allowed.includes(getPath(intake, path) ?? ''),
  );
}

/** Which of a choice field's options matches the current answers, or -1. */
export function chosenIndex(field: DraftField, intake: Intake): number {
  return (field.choices ?? []).findIndex((choice) =>
    Object.entries(choice.sets).every(([path, value]) => getPath(intake, path) === value),
  );
}

export const money = (amount: number) =>
  new Intl.NumberFormat('en-US', {
    style: 'currency',
    currency: 'USD',
    minimumFractionDigits: Number.isInteger(amount) ? 0 : 2,
  }).format(amount);
