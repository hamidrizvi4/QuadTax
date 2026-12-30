import { engineIsWell } from '@/lib/engine';

export const dynamic = 'force-dynamic';

/** For an outside monitor: 200 when both the website and the engine work, else 503. */
export async function GET() {
  const ok = await engineIsWell();
  return Response.json({ ok }, { status: ok ? 200 : 503, headers: { 'cache-control': 'no-store' } });
}
