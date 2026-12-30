import { forward } from '@/lib/engine';

type Context = { params: Promise<{ step?: string[] }> };

const STEPS = ['new/options', 'new', 'sign-in/options', 'sign-in', 'sign-out'];

const notFound = () => new Response(null, { status: 404 });

export async function GET(req: Request, { params }: Context) {
  return (await params).step ? notFound() : forward(req, '/account');
}

export async function DELETE(req: Request, { params }: Context) {
  return (await params).step ? notFound() : forward(req, '/account');
}

export async function POST(req: Request, { params }: Context) {
  const step = (await params).step?.join('/') ?? '';
  return STEPS.includes(step) ? forward(req, `/account/${step}`) : notFound();
}
