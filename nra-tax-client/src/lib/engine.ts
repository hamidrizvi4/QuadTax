// Server-side only: the engine API key must never reach the browser bundle.
// Browsers call our same-origin /api routes; those forward here.

const BASE = process.env.QUADTAX_ENGINE_URL ?? 'http://localhost:8000/api/v1';

/** Forwards a request to the tax engine, streaming the body both ways. */
export async function forward(req: Request, path: string): Promise<Response> {
  const key = process.env.QUADTAX_API_KEY;
  if (!key) return problem(503, 'The server is missing its engine key.');

  const headers = new Headers({ authorization: `Bearer ${key}` });
  // The engine limits requests per visitor, so it needs the visitor's address.
  for (const name of ['content-type', 'x-forwarded-for']) {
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
    return problem(502, 'The tax engine is not reachable. Try again in a minute.');
  }
  const out = new Headers({ 'cache-control': 'no-store' });
  for (const name of ['content-type', 'content-disposition', 'content-length']) {
    const value = upstream.headers.get(name);
    if (value) out.set(name, value);
  }
  return new Response(upstream.status === 204 ? null : upstream.body, {
    status: upstream.status,
    headers: out,
  });
}

function problem(status: number, detail: string): Response {
  return Response.json({ detail }, { status });
}
