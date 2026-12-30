// Server-side only: the engine API key must never reach the browser bundle.
// Browsers call our same-origin /api routes; those forward here.
import { alertTeam } from '@/lib/alert';

const BASE = process.env.QUADTAX_ENGINE_URL ?? 'http://localhost:8000/api/v1';

const MB = 1024 * 1024;

/** Forwards a request to the tax engine, streaming the body both ways. */
export async function forward(req: Request, path: string): Promise<Response> {
  const key = process.env.QUADTAX_API_KEY;
  if (!key) return problem(503, 'The server is missing its engine key.');

  // The engine refuses these too, but only after most of the upload has travelled.
  const isUpload = path === '/ocr';
  if (Number(req.headers.get('content-length')) > (isUpload ? 15.1 : 2) * MB) {
    return problem(413, isUpload ? 'Files can be up to 15 MB.' : 'This request is too large.');
  }

  const headers = new Headers({ authorization: `Bearer ${key}` });
  // The engine limits requests per visitor, so it needs the visitor's address. It
  // believes only the part that our own proxy added (docs/operations.md). The cookie says
  // who is signed in, and the origin proves that our own page is asking.
  for (const name of ['content-type', 'x-forwarded-for', 'cookie', 'origin']) {
    const value = req.headers.get(name);
    if (value) headers.set(name, value);
  }
  const init: RequestInit & { duplex?: 'half' } = {
    method: req.method,
    headers,
    cache: 'no-store',
    signal: req.signal,
  };
  if (req.method === 'POST') {
    init.body = req.body;
    init.duplex = 'half';
  }

  let upstream: Response;
  try {
    upstream = await fetch(BASE + path, init);
  } catch {
    // A filer who closes the tab ends the request too. That is no failure.
    if (!req.signal.aborted) void alertTeam('the engine does not answer');
    return problem(502, 'The tax engine is not reachable. Try again in a minute.');
  }
  const out = new Headers({ 'cache-control': 'no-store' });
  for (const name of ['content-type', 'content-disposition', 'content-length', 'retry-after']) {
    const value = upstream.headers.get(name);
    if (value) out.set(name, value);
  }
  for (const cookie of upstream.headers.getSetCookie()) out.append('set-cookie', cookie);
  return new Response(upstream.status === 204 ? null : upstream.body, {
    status: upstream.status,
    headers: out,
  });
}

/** Whether the engine runs and has everything it needs. */
export async function engineIsWell(): Promise<boolean> {
  try {
    const signal = AbortSignal.timeout(5000);
    return (await fetch(`${BASE}/healthz`, { cache: 'no-store', signal })).ok;
  } catch {
    return false;
  }
}

function problem(status: number, detail: string): Response {
  return Response.json({ detail }, { status });
}
