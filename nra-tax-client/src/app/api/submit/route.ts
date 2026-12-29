import { forward } from '@/lib/engine';

export function POST(req: Request) {
  return forward(req, '/submit');
}
