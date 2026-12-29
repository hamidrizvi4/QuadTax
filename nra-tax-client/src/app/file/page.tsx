import type { Metadata } from 'next';

import { FilingApp } from '@/components/filing/FilingApp';

export const metadata: Metadata = {
  title: 'Your 2025 return',
  robots: { index: false },
};

export default function FilePage() {
  return <FilingApp />;
}
