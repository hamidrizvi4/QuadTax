import { forward } from '@/lib/engine';

export async function DELETE(req: Request, { params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  return forward(req, `/filings/${encodeURIComponent(id)}`);
}
