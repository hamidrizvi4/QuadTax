# QuadTax client

Next.js 16 app with two parts:

- `/`: the marketing page. A scroll story in three.js (`src/components/story`).
- `/file`: the whole filing on one page: Documents, Details, Forms (`src/components/filing`).

```bash
npm install
cp .env.example .env.local   # engine address and key, server-side only
npm run dev                  # http://localhost:3000 (not 127.0.0.1), needs the engine on :8000
```

After an API change in the engine, run `npm run sync-api` and commit
`openapi.json` and `src/lib/api-types.ts`. CI fails when they drift.

## How it fits together

- The browser only calls our own `/api/*` routes. `src/lib/engine.ts` forwards
  them to the engine with the API key, which never reaches the browser.
- The questions are not written here. The engine's draft lists the fields, which of
  them still need an answer, and when to show them; `Details.tsx` renders that list.
- Sign-in, consent and the session cookie belong to the engine; `engine.ts` passes the
  cookie on. Without a session the app shows `SignIn.tsx`, without a consent `Consent.tsx`.
  Answers stay in memory while a filer signs in again, and are dropped for another filer.
- Nothing else is saved in the browser. Closing the tab forgets the answers; finished forms
  can be opened again with the passkey for 24 hours.
- `/api/health` is for an outside monitor. `src/lib/alert.ts` sends errors to a chat channel.
- Blue text means "filled in by QuadTax" everywhere, including the 3D scene.
- `Glass.tsx` bends what lies behind its edge. That needs a Chromium browser; Safari
  and Firefox show frosted glass instead.

## The 3D story

`scene.ts` is one timeline from 0 to 5, one step per chapter; `textures.ts` draws the
papers and `objects.ts` builds the models. The form in it is the real 2025
Form 1040-NR and the values and amounts are engine output for a made-up student
(`form-fields.json`, `public/story`). With "reduce motion" it shows one still per
chapter. three.js loads after the text is on screen.
