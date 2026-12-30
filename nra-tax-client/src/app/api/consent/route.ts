import { forward } from '@/lib/engine';

export function GET(req: Request) {
  return forward(req, '/consent');
}

export function POST(req: Request) {
  return forward(req, '/consent');
}
