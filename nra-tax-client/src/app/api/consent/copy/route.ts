import { forward } from '@/lib/engine';

export function GET(req: Request) {
  return forward(req, '/consent/copy');
}
