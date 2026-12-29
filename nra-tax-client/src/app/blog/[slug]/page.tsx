import type { Metadata } from 'next';
import Link from 'next/link';
import { notFound } from 'next/navigation';

import { SiteFooter } from '@/components/SiteFooter';
import { SiteNav } from '@/components/SiteNav';
import { BLOG_POSTS, formatDate, getPost } from '@/lib/blog-posts';

type Props = { params: Promise<{ slug: string }> };

export function generateStaticParams() {
  return BLOG_POSTS.map(({ slug }) => ({ slug }));
}

export async function generateMetadata({ params }: Props): Promise<Metadata> {
  const post = getPost((await params).slug);
  return post ? { title: post.title, description: post.excerpt } : { title: 'Article not found' };
}

export default async function BlogPostPage({ params }: Props) {
  const post = getPost((await params).slug);
  if (!post) notFound();

  return (
    <>
      <SiteNav />
      <main className="mx-auto min-h-dvh max-w-3xl px-5 pb-28 pt-36 sm:px-8 sm:pt-44">
        <article>
          <h1 className="display text-4xl sm:text-6xl">{post.title}</h1>
          <time dateTime={post.date} className="mt-6 block text-muted">{formatDate(post.date)}</time>
          <div className="mt-10 grid gap-10">
            {post.sections.map((section, i) => (
              <section key={i} className="grid gap-4">
                {section.heading && (
                  <h2 className="text-2xl font-semibold tracking-tight">{section.heading}</h2>
                )}
                {section.paragraphs.map((p) => (
                  <p key={p} className="text-lg leading-relaxed text-ink/80">{p}</p>
                ))}
              </section>
            ))}
          </div>
        </article>
        <Link href="/file" className="btn btn-primary mt-14">Start my return</Link>
      </main>
      <SiteFooter />
    </>
  );
}
