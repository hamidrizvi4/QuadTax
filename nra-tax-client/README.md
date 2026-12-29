# QuadTax client

Next.js 16 app with two parts:

- `/`: the marketing page. A scroll story in three.js (`src/components/story`).
- `/file`: the whole filing on one page: Documents, Details, Forms (`src/components/filing`).

```bash
npm install
cp .env.example .env.local   # engine address and key, server-side only
npm run dev                  # http://localhost:3000, needs the engine on :8000
```

After an API change in the engine, run `npm run sync-api` and commit
`openapi.json` and `src/lib/api-types.ts`. CI fails when they drift.

## How it fits together

- The browser only calls our own `/api/*` routes. `src/lib/engine.ts` forwards
  them to the engine with the API key, which never reaches the browser.
- The questions are not written here. The engine's draft lists the fields, which of
  them still need an answer, and when to show them; `Details.tsx` renders that list.
- Nothing is saved in the browser. Closing the tab forgets the filing.
- Blue text means "filled in by QuadTax" everywhere, including the 3D scene.
- `Glass.tsx` bends what lies behind its edge. That needs a Chromium browser; Safari
  and Firefox show frosted glass instead.

## The 3D story

`scene.ts` is one timeline from 0 to 5, one step per chapter; `textures.ts` draws the
papers and `objects.ts` builds the models. The form in it is the real 2025
Form 1040-NR and the values and amounts are engine output for a made-up student
(`form-fields.json`, `public/story`). With "reduce motion" it shows one still per
chapter. three.js loads after the text is on screen.
