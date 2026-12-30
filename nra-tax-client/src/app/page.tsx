import Link from 'next/link';

import { Glass } from '@/components/Glass';
import { SiteFooter } from '@/components/SiteFooter';
import { SiteNav } from '@/components/SiteNav';
import { StoryCanvas } from '@/components/story/StoryCanvas';

/** Amounts: the engine's own result for the made-up student shown in the scene. */
const REFUNDS = [
  ['Federal refund', '$511.00'],
  ['New York refund', '$319.00'],
  ['Social Security and Medicare', '$1,912.50'],
];

const CHAPTERS = [
  <div key="papers">
    <h1 className="display text-[clamp(2.6rem,5.4vw,4.9rem)]">
      <span className="block">Your papers in.</span> Your US tax return out.
    </h1>
    <p className="mt-6 max-w-md text-lg text-muted sm:text-xl">
      For international students and scholars. Upload your W-2, I-94 and passport. We fill in every
      form, you sign.
    </p>
    <div className="mt-8 flex flex-wrap gap-3">
      <Link href="/file" className="btn btn-primary min-h-13 px-7 text-lg">Start my return</Link>
      <a href="#how" className="btn btn-quiet min-h-13 px-6 text-lg max-sm:hidden">See how it works</a>
    </div>
  </div>,
  <Chapter key="gather" title="Five papers. You already have them.">
    Passport, I-94, I-20 or DS-2019, W-2 and 1042-S. Phone photos are fine, in any order. Missing
    one? Start with what you have.
  </Chapter>,
  <Chapter key="read" title="We read them, so you don’t type them.">
    A whole stack takes a few seconds. Every value shows which paper it came from, so you can
    check it at a glance.
  </Chapter>,
  <Chapter key="fill" title={<>Then the <span className="whitespace-nowrap">1040-NR</span> fills itself in.</>}>
    AI only reads. The tax itself is plain, tested code: your treaty, the IRS tax tables, New York’s
    rules. If your case needs a person, we stop and tell you.
  </Chapter>,
  <Chapter key="envelopes" title="Every form lands in the right envelope.">
    The IRS, New York and the Social Security refund each have their own address. You get one PDF
    for each, in mailing order, with a checklist of what to sign.
  </Chapter>,
  <Chapter key="refund" title="And money comes back.">
    Employers sometimes take Social Security tax from F-1 and J-1 students who don’t owe it. We spot
    it on your W-2 and write the claim.
    <span className="mt-6 block max-w-sm text-base text-ink">
      {REFUNDS.map(([name, amount]) => (
        <span key={name} className="flex justify-between gap-6 border-t border-line py-2">
          {name} <span className="text-pen">{amount}</span>
        </span>
      ))}
      <span className="flex justify-between gap-6 border-t-2 border-ink py-2.5 text-xl font-semibold">
        Total <span className="text-pen">$2,742.50</span>
      </span>
      <span className="block text-sm text-muted">
        Made-up PhD student from China with $25,000 in wages. Real output of our engine.
      </span>
    </span>
    <Link href="/file" className="btn btn-primary mt-6">Start my return</Link>
  </Chapter>,
];

const FROM_PAPERS = [
  'Name', 'Date of birth', 'Social Security number', 'Citizenship', 'Passport number', 'US address',
  'Visa type', 'Every entry and exit', 'First year in the US', 'School and adviser', 'Occupation',
  'Employer', 'Wages', 'Scholarships', 'Federal tax withheld', 'State tax withheld',
  'Social Security withheld', 'Medicare withheld', 'Treaty country',
];
const FROM_YOU = [
  'Your home address abroad',
  'What your scholarship paid for',
  'Whether you filed a US return before',
  'Where you lived, and for how many months',
  'Whether you have a bank account outside the US',
];

const FORMS = [
  ['1040-NR', 'The nonresident income tax return, with Schedules OI, A and NEC'],
  ['8843', 'Your days in the US. Needed even with no income'],
  ['843 and 8316', 'Claims back Social Security and Medicare tax'],
  ['W-7', 'Applies for a tax number if you have none'],
  ['IT-203', 'New York for nonresidents, with IT-203-B and IT-203-D'],
];
const NOT_YET = [
  'Filing online. You print and mail, as the packet explains',
  'Tax returns for states other than New York',
  'The year you change from nonresident to resident',
  'Lower treaty rates on interest and royalties. Dividends are covered',
  'New York forms IT-2 and IT-201. We tell you when you need one',
];

const QUESTIONS = [
  [
    'I had no income. Do I still have to file?',
    'Usually yes. Students and scholars on F, J, M or Q visas send in Form 8843 even without income. We fill it in from your passport, I-94 and I-20.',
  ],
  [
    'Does AI calculate my tax?',
    'No. An AI model reads what is printed on your papers. The tax is calculated by ordinary code that gives the same answer every time. We test it against returns worked out by hand.',
  ],
  [
    'What if you read something wrong?',
    'Before anything is calculated, you see every value and the paper it came from. You can correct all of them.',
  ],
  [
    'Is my treaty included?',
    'We have the rules for all 65 countries with a tax treaty: student pay, scholarships, the pay of professors and researchers, and dividends. If one applies, we use it and name the article. If we are not sure, we stop instead of guessing.',
  ],
  [
    'What happens to my documents?',
    'We read them on our server and do not save them. If you agree, their text goes to an AI service, which must not store it. We take out your tax and passport numbers first. Your finished forms are encrypted, open only with your passkey, and are deleted after 24 hours, or right away if you press delete.',
  ],
  [
    'Do I need an account?',
    'You sign in with a passkey: your fingerprint, face or PIN on your own device. There is no password and we do not ask for your email.',
  ],
  [
    'Can I use this if I am a resident for tax purposes?',
    'Not yet. We check your days in the US first and tell you if a nonresident return is the wrong form for you.',
  ],
];

function Chapter({ title, children }: { title: React.ReactNode; children: React.ReactNode }) {
  return (
    <div>
      <h2 className="display text-[clamp(2.1rem,4.3vw,3.9rem)]">{title}</h2>
      <div className="mt-5 max-w-md text-lg text-muted sm:text-xl">{children}</div>
    </div>
  );
}

export default function Home() {
  return (
    <>
      <SiteNav />
      <main>
        <div data-story className="relative">
          <StoryCanvas chapters={CHAPTERS.length} />
          {CHAPTERS.map((chapter, i) => (
            <section key={i} id={i === 1 ? 'how' : undefined} className="relative h-[170svh] scroll-mt-0">
              <div className="sticky top-0 mx-auto flex h-svh max-w-[88rem] items-end overflow-x-clip px-5 pb-8 lg:px-10 lg:items-center lg:pb-0">
                <div className="w-full max-lg:-mx-5 max-lg:w-screen max-lg:shrink-0 max-lg:-mb-8 max-lg:bg-[linear-gradient(to_top,transparent,#fff_2rem,#fff_78%,transparent)] max-lg:px-5 max-lg:pb-8 max-lg:pt-20 lg:w-[43%]">
                  {chapter}
                </div>
              </div>
            </section>
          ))}
        </div>

        <section id="film" className="mx-auto max-w-6xl scroll-mt-28 px-5 pt-24 sm:px-8 sm:pt-36">
          <h2 className="display text-4xl sm:text-6xl">See it in 41 seconds.</h2>
          {/* Nothing but the still is loaded until someone presses play. The film has no sound. */}
          <video
            controls
            playsInline
            preload="none"
            poster="/film/poster.webp"
            width={1920}
            height={1080}
            aria-describedby="film-text"
            className="mt-10 aspect-video h-auto w-full rounded-[20px] bg-wash shadow-[0_0_0_1px_var(--color-line)] sm:rounded-[36px]"
          >
            <source src="/film/quadtax.mp4" type="video/mp4" />
            <a href="/film/quadtax.mp4">Watch the film</a>
          </video>
          <p id="film-text" className="mt-4 text-muted">
            No sound. A made-up student adds five papers, answers a few questions and gets eight filled
            forms and $2,742.50 back.
          </p>
        </section>

        <section className="mx-auto max-w-6xl px-5 py-24 sm:px-8 sm:py-36">
          <h2 className="display max-w-3xl text-4xl sm:text-6xl">You answer a handful of questions. Your papers answer the rest.</h2>
          <div className="mt-12 grid gap-6 lg:grid-cols-[1.7fr_1fr]">
            <div className="rounded-[36px] bg-wash p-7 sm:p-10">
              <h3 className="text-xl font-semibold">From your papers</h3>
              <ul className="mt-5 flex flex-wrap gap-2">
                {FROM_PAPERS.map((x) => (
                  <li key={x} className="rounded-full bg-white px-4 py-2 text-pen">{x}</li>
                ))}
              </ul>
            </div>
            <div className="rounded-[36px] p-7 shadow-[inset_0_0_0_1px_var(--color-line)] sm:p-10">
              <h3 className="text-xl font-semibold">From you</h3>
              <ul className="mt-4">
                {FROM_YOU.map((x) => (
                  <li key={x} className="border-t border-line py-3 first:border-0">{x}</li>
                ))}
              </ul>
            </div>
          </div>
        </section>

        <section id="forms" className="mx-auto max-w-6xl scroll-mt-28 px-5 pb-24 sm:px-8 sm:pb-36">
          <h2 className="display text-4xl sm:text-6xl">The forms we fill in</h2>
          <dl className="mt-10">
            {FORMS.map(([name, what]) => (
              <div key={name} className="grid gap-x-8 gap-y-1 border-t border-line py-5 sm:grid-cols-[17rem_1fr] sm:items-baseline">
                <dt className="text-2xl font-semibold tracking-tight">{name}</dt>
                <dd className="text-lg text-muted">{what}</dd>
              </div>
            ))}
          </dl>
          <h3 className="mt-14 text-2xl font-semibold tracking-tight">Not yet</h3>
          <ul className="mt-4 grid gap-x-10 text-lg text-muted sm:grid-cols-2">
            {NOT_YET.map((x) => (
              <li key={x} className="border-t border-line py-3.5">{x}</li>
            ))}
          </ul>
        </section>

        <section id="questions" className="mx-auto max-w-6xl scroll-mt-28 px-5 pb-28 sm:px-8 sm:pb-36">
          <h2 className="display text-4xl sm:text-6xl">Questions</h2>
          <div className="mt-8">
            {QUESTIONS.map(([q, a]) => (
              <details key={q} className="group border-t border-line py-5">
                <summary className="flex cursor-pointer list-none items-center justify-between gap-6 text-xl font-medium tracking-tight [&::-webkit-details-marker]:hidden">
                  {q}
                  <span aria-hidden className="text-2xl font-light text-muted transition-transform duration-200 ease-out group-open:rotate-45">+</span>
                </summary>
                <p className="mt-3 max-w-2xl text-lg text-muted">{a}</p>
              </details>
            ))}
          </div>
          <Glass radius={44} className="mt-20">
            <div className="flex flex-col items-start justify-between gap-6 px-7 py-10 sm:flex-row sm:items-center sm:px-12 sm:py-14">
              <p className="display max-w-xl text-3xl sm:text-5xl">Got your W-2? Then you can start.</p>
              <Link href="/file" className="btn btn-primary min-h-13 px-7 text-lg">Start my return</Link>
            </div>
          </Glass>
        </section>
      </main>
      <SiteFooter />
    </>
  );
}
