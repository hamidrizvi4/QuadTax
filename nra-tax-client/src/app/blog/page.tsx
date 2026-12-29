import type { Metadata } from 'next';
import Link from 'next/link';

import { SiteFooter } from '@/components/SiteFooter';
import { SiteNav } from '@/components/SiteNav';
import { BLOG_POSTS, formatDate } from '@/lib/blog-posts';

export const metadata: Metadata = {
  title: 'Articles',
  description: 'US tax for international students, explained without jargon.',
};

export default function BlogIndexPage() {
  return (
    <>
      <SiteNav />
      <main className="mx-auto min-h-dvh max-w-3xl px-5 pb-28 pt-36 sm:px-8 sm:pt-44">
        <h1 className="display text-5xl sm:text-6xl">Articles</h1>
        <ul className="mt-12">
          {BLOG_POSTS.map((post) => (
            <li key={post.slug} className="border-t border-line">
              <Link href={`/blog/${post.slug}`} className="group block rounded-xl py-8">
                <h2 className="text-2xl font-semibold tracking-tight transition-colors group-hover:text-pen">
                  {post.title}
                </h2>
                <p className="mt-2 text-lg text-muted">{post.excerpt}</p>
                <time dateTime={post.date} className="mt-3 block text-sm text-muted">
                  {formatDate(post.date)}
                </time>
              </Link>
            </li>
          ))}
        </ul>
      </main>
      <SiteFooter />
    </>
  );
}
