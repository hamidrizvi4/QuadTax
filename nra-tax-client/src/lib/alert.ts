// Server-side only. The engine does the same for its own errors (src/api/alerts.py).

const QUIET_MS = 3_600_000; // between two alerts of the same kind
const lastSent = new Map<string, number>();

/** Tells the team's chat that something broke. Say what and where, never whose data. */
export async function alertTeam(what: string): Promise<void> {
  const url = process.env.QUADTAX_ALERT_WEBHOOK;
  if (!url || Date.now() - (lastSent.get(what) ?? 0) < QUIET_MS) return;
  lastSent.set(what, Date.now());
  const field = /(^|\.)discord(app)?\.com$/.test(new URL(url).hostname) ? 'content' : 'text';
  try {
    await fetch(url, {
      method: 'POST',
      headers: { 'content-type': 'application/json' },
      body: JSON.stringify({ [field]: `QuadTax website: ${what}` }),
      signal: AbortSignal.timeout(10_000),
    });
  } catch {
    console.error('An alert could not be sent.');
  }
}
