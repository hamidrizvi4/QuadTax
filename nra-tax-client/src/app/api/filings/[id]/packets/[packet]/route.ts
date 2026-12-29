import { forward } from '@/lib/engine';

export async function GET(
  req: Request,
  { params }: { params: Promise<{ id: string; packet: string }> },
) {
  const { id, packet } = await params;
  return forward(
    req,
    `/filings/${encodeURIComponent(id)}/packets/${encodeURIComponent(packet)}`,
  );
}
