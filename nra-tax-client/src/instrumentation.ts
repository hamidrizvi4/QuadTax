import type { Instrumentation } from 'next';

import { alertTeam } from '@/lib/alert';

/** The message of an error can quote a filer's data, so only its kind is passed on. */
export const onRequestError: Instrumentation.onRequestError = async (error, request, context) => {
  const kind = error instanceof Error ? error.name : 'Error';
  await alertTeam(`${kind} in ${request.method} ${context.routePath}`);
};
