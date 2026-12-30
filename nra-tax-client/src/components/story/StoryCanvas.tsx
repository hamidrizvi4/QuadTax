'use client';

import { useEffect, useRef, useState } from 'react';

import type { StoryScene } from './scene';

/** Draws the scene behind the chapters of its parent and follows their scroll position. */
export function StoryCanvas({ chapters }: { chapters: number }) {
  const canvas = useRef<HTMLCanvasElement>(null);
  const [state, setState] = useState<'loading' | 'ready' | 'failed'>('loading');

  useEffect(() => {
    const el = canvas.current!;
    const track = el.closest<HTMLElement>('[data-story]')!;
    const still = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    let story: StoryScene | undefined;
    let gone = false;

    const progress = () => {
      const chapter = track.offsetHeight / chapters;
      // Words are pinned for the first part of each chapter; aim the scene at its middle.
      return -track.getBoundingClientRect().top / chapter - 0.2;
    };
    const onScroll = () => story?.setProgress(progress());
    let inView = true;
    const updateRunning = () => story?.run(inView && !document.hidden && !still);
    const observer = new IntersectionObserver(([entry]) => {
      inView = entry.isIntersecting;
      updateRunning();
    });

    // three.js loads only here, after the words are on screen.
    import('./scene')
      .then((m) => m.createStory(el, still))
      .then((created) => {
        if (gone) return created.dispose();
        story = created;
        onScroll();
        story.settle();
        observer.observe(track);
        updateRunning();
        setState('ready');
      })
      .catch(() => setState('failed')); // no WebGL: the still image below takes over

    window.addEventListener('scroll', onScroll, { passive: true });
    document.addEventListener('visibilitychange', updateRunning);
    return () => {
      gone = true;
      window.removeEventListener('scroll', onScroll);
      document.removeEventListener('visibilitychange', updateRunning);
      observer.disconnect();
      story?.dispose();
    };
  }, [chapters]);

  return (
    // The outer box ends with the story, so the scene cannot stay on top of what follows.
    <div aria-hidden className="absolute inset-0">
      <div className="sticky top-0 h-svh overflow-hidden">
        {state === 'failed' ? (
          // eslint-disable-next-line @next/next/no-img-element
          <img
            src="/story/it203.webp"
            alt=""
            className="absolute right-[8%] top-[16%] w-[34%] rotate-3 rounded shadow-2xl max-lg:hidden"
          />
        ) : (
          <canvas
            ref={canvas}
            className={`block size-full transition-opacity duration-700 ease-out ${state === 'ready' ? 'opacity-100' : 'opacity-0'}`}
          />
        )}
      </div>
    </div>
  );
}
