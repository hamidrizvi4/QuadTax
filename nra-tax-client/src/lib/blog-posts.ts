export interface BlogPost {
  slug: string;
  title: string;
  excerpt: string;
  date: string;
  sections: { heading?: string; paragraphs: string[] }[];
}

export const BLOG_POSTS: BlogPost[] = [
  {
    slug: 'fica-refund-most-students-never-claim',
    title: 'Social Security tax you may not owe, and how to get it back',
    excerpt:
      'F-1 and J-1 students are usually exempt for their first five years. If your W-2 shows Social Security tax anyway, there is a form for that.',
    date: '2026-12-29',
    sections: [
      {
        paragraphs: [
          'Students on F-1, J-1 and M-1 visas who are nonresidents for tax purposes do not pay Social Security and Medicare tax on work their visa allows. That usually covers the first five calendar years in the US. Payroll systems do not always know this, so the tax gets taken from your pay.',
          'Look at boxes 4 and 6 of your W-2. On $30,000 of wages the two add up to $2,295. Your income tax return will not give that money back, because it is a different tax.',
        ],
      },
      {
        heading: 'Ask your employer first',
        paragraphs: [
          'The IRS wants you to ask the employer for a refund before you ask the IRS. Often a payroll office can fix it in one step. Keep their answer.',
          'If they refuse or do not answer, you file Form 843 with Form 8316. It goes in its own envelope, separate from your tax return, to the IRS in Ogden, Utah.',
        ],
      },
      {
        heading: 'What QuadTax does',
        paragraphs: [
          'We read boxes 4 and 6 from your W-2, check your visa and years in the US, and prepare the claim with the calculation written out. You add copies of your W-2, visa, I-94 and I-20, sign, and mail it.',
        ],
      },
    ],
  },
  {
    slug: 'new-york-and-your-tax-treaty',
    title: 'New York and your tax treaty',
    excerpt:
      'If a treaty makes part of your pay tax-free on your federal return, New York leaves it out too. Where you live matters more.',
    date: '2026-12-29',
    sections: [
      {
        paragraphs: [
          'A New York return starts from your federal numbers. Income that a treaty keeps out of your federal return is therefore also out of your New York return. An earlier version of this article said the opposite. That was wrong, and we have corrected it and our calculation.',
        ],
      },
      {
        heading: 'Resident or nonresident of New York',
        paragraphs: [
          'New York decides this by its own rules, not by your visa. You can be a nonresident for the IRS and a resident for New York in the same year.',
          'The question is whether you kept a permanent home in the state for most of the year and spent more than 183 days there. A university dorm room usually does not count as a permanent home. An apartment you rent for ten months or more usually does.',
          'Nonresidents file Form IT-203. Residents file Form IT-201, which QuadTax does not fill in yet. We tell you when you need it.',
        ],
      },
    ],
  },
  {
    slug: 'how-the-deterministic-engine-works',
    title: 'How QuadTax calculates your return',
    excerpt: 'AI reads your papers. Ordinary code does the tax. Here is where the line runs, and why.',
    date: '2026-12-29',
    sections: [
      {
        paragraphs: [
          'Language models are good at reading a crumpled W-2 and bad at being right every time. A tax return needs both, so we split the work.',
          'The model gets one document at a time and copies what is printed into fixed boxes. It is told never to calculate or correct. Passport numbers are checked with the check digits printed on the passport itself.',
        ],
      },
      {
        heading: 'From there on, no AI',
        paragraphs: [
          'Your days in the US decide whether you are a nonresident. The codes on your 1042-S decide how each payment is taxed. Your treaty decides what is exempt and up to which amount. The tax comes from the IRS tax tables, and New York has its own calculation.',
          'All of this is plain code. The same papers give the same return every time, and every number can be recalculated by hand. We do that: our tests compare complete returns with numbers worked out on paper.',
        ],
      },
      {
        heading: 'When we stop',
        paragraphs: [
          'Some cases are outside what we have checked, for example the year you change from nonresident to resident. Then we stop, tell you why, and suggest a professional instead of printing a guess.',
        ],
      },
    ],
  },
];

export const getPost = (slug: string) => BLOG_POSTS.find((p) => p.slug === slug);

export const formatDate = (date: string) =>
  new Date(`${date}T00:00:00`).toLocaleDateString('en-US', {
    month: 'long',
    day: 'numeric',
    year: 'numeric',
  });
