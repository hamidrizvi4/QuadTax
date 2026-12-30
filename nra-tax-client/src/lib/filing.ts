import {
  startAuthentication,
  startRegistration,
  type PublicKeyCredentialCreationOptionsJSON,
  type PublicKeyCredentialRequestOptionsJSON,
} from '@simplewebauthn/browser';

import type { components } from '@/lib/api-types';

type Schemas = components['schemas'];
export type Documents = Schemas['OcrResult'];
export type Draft = Schemas['Draft'];
export type DraftField = Schemas['DraftField'];
export type Intake = Schemas['IntakePayload'];
export type Packet = Schemas['Packet'];
export type Filing = Schemas['TaxProcessResponse'];
export type Stay = Schemas['IntakeStay'];
export type Me = Schemas['Me'];
export type ConsentText = Schemas['ConsentText'];

export const TAX_YEAR = 2025;

// ── Engine calls ─────────────────────────────────────────────────────────

/** The engine stopped on purpose: this return needs a person. */
export class NeedsReview extends Error {
  constructor(public reasons: string[]) {
    super('This return needs a tax professional.');
  }
}

/** Answers the engine cannot accept, with the field each problem belongs to. */
export class InvalidAnswers extends Error {
  constructor(public problems: { path: string; message: string }[]) {
    super(problems.map((p) => p.message).join(' '));
  }
}

/** Nothing is wrong with what was sent, so the same thing can work later. */
export class TryLater extends Error {
  /** ``seconds``: when to try again without asking; 0 leaves that to the filer. */
  constructor(message: string, public seconds = 0) {
    super(message);
  }
}

/** Sent to the window when a request needs a sign-in or a consent first. */
export const ACCESS_LOST = 'access-lost';

async function call<T>(path: string, init: RequestInit): Promise<T> {
  let res: Response;
  try {
    res = await fetch(path, init);
  } catch {
    throw new TryLater('No connection. Check your internet and try again.');
  }
  if (res.ok) return res.status === 204 ? (undefined as T) : res.json();

  const detail = (await res.json().catch(() => null))?.detail;
  if (detail?.error === 'signed_out' || detail?.error === 'consent_required') {
    window.dispatchEvent(new Event(ACCESS_LOST));
    throw new TryLater('You were signed out. Sign in, then try again.');
  }
  if (detail?.error === 'human_review_required') throw new NeedsReview(detail.reasons);
  if (detail?.error === 'missing_information') {
    const labels = detail.fields.map((f: { label: string }) => f.label).join(', ');
    throw new Error(`Still missing: ${labels}.`);
  }
  if (res.status === 429) throw new TryLater('Too many requests. Wait a minute, then try again.');
  if (Array.isArray(detail)) {
    // Pydantic: [{loc: ["body", "intake", "residency", "travel", 0], msg: "Value error, …"}]
    throw new InvalidAnswers(
      detail.map(({ loc, msg }: { loc: (string | number)[]; msg: string }) => {
        const row = loc.findIndex((part) => typeof part === 'number');
        return {
          path: loc.slice(2, row < 0 ? undefined : row).join('.'),
          message: msg.replace(/^Value error, /, ''),
        };
      }),
    );
  }
  const message = typeof detail === 'string' ? detail : 'Something went wrong. Try again.';
  if (res.status > 500) throw new TryLater(message, Number(res.headers.get('retry-after')));
  throw new Error(message);
}

const post = <T>(path: string, body: unknown = {}) =>
  call<T>(path, {
    method: 'POST',
    headers: { 'content-type': 'application/json' },
    body: JSON.stringify(body),
  });

// ── Who is signed in ─────────────────────────────────────────────────────

/** The signed-in filer, or null. */
export async function whoAmI(): Promise<Me | null> {
  const res = await fetch('/api/account').catch(() => null);
  if (res?.status === 401) return null;
  if (!res?.ok) throw new Error('We cannot reach our server. Try again in a minute.');
  return res.json();
}

/** Asks the device for a fingerprint, face or PIN. */
async function withDevice<T>(work: () => Promise<T>): Promise<T> {
  try {
    return await work();
  } catch (e) {
    if ((e as Error).name === 'NotAllowedError') {
      throw new Error('That was cancelled or took too long. Try again.');
    }
    if ((e as Error).name === 'NotSupportedError') {
      throw new Error('This device cannot make a passkey. Use a phone or a newer computer.');
    }
    throw e;
  }
}

export async function createPasskey(): Promise<void> {
  const options = await post<PublicKeyCredentialCreationOptionsJSON>('/api/account/new/options');
  await post('/api/account/new', await withDevice(() => startRegistration({ optionsJSON: options })));
}

export async function signIn(): Promise<void> {
  const options = await post<PublicKeyCredentialRequestOptionsJSON>('/api/account/sign-in/options');
  await post('/api/account/sign-in', await withDevice(() => startAuthentication({ optionsJSON: options })));
}

export const signOut = () => post<void>('/api/account/sign-out');
export const deleteAccount = () => call<void>('/api/account', { method: 'DELETE' });

export const consentText = () => call<ConsentText>('/api/consent', {});
export const signConsent = (version: string, name: string) =>
  post<void>('/api/consent', { version, name });

// ── The return ───────────────────────────────────────────────────────────

/** Reads one paper. When many people upload at once, it waits up to a minute for its turn. */
export async function readDocument(file: File): Promise<Documents> {
  const form = new FormData();
  form.append('file', file);
  form.append('tax_year', String(TAX_YEAR));
  const stop = Date.now() + 60_000;
  for (;;) {
    try {
      return await call('/api/ocr', { method: 'POST', body: form });
    } catch (e) {
      const seconds = e instanceof TryLater ? e.seconds : 0;
      if (!seconds || Date.now() > stop) throw e;
      await new Promise((go) => setTimeout(go, seconds * (1 + Math.random()) * 1000));
    }
  }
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
