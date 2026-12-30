'use client';

import { useState } from 'react';
import { ArrowDownToLine, Info } from 'lucide-react';

import { Glass } from '@/components/Glass';
import { eraseFiling, money, packetUrl, type Filing, type Packet } from '@/lib/filing';

export function ResultsStep({
  filing,
  onEdit,
  onErased,
}: {
  filing: Filing;
  /** Missing for a filer who came back: the answers were never saved. */
  onEdit?: () => void;
  onErased: () => void;
}) {
  const [confirming, setConfirming] = useState(false);
  const [error, setError] = useState('');
  const count = filing.packets.length;

  async function erase() {
    try {
      await eraseFiling(filing.filing_id);
      onErased();
    } catch (e) {
      setError((e as Error).message);
    }
  }

  return (
    <div>
      <h1 className="display text-4xl sm:text-6xl">Your forms are ready</h1>
      <p className="mt-4 max-w-xl text-lg text-muted">
        {count === 1
          ? 'One PDF for one envelope. Print it, sign it and mail it.'
          : `${count === 2 ? 'Two' : 'Three'} PDFs for ${count === 2 ? 'two' : 'three'} envelopes, because each goes to a different office. Print them, sign them and mail them.`}
      </p>

      <ul className="mt-10 grid gap-6">
        {filing.packets.map((p) => (
          <PacketCard key={p.id} filingId={filing.filing_id} packet={p} />
        ))}
      </ul>

      {(filing.notices ?? []).length > 0 && (
        <section className="mt-14">
          <h2 className="text-2xl font-semibold tracking-tight">Before you file</h2>
          <ul className="mt-4 grid gap-3">
            {filing.notices!.map((n) => (
              <li key={n} className="flex gap-3 rounded-3xl bg-wash px-5 py-4">
                <Info className="mt-0.5 size-5 shrink-0 text-pen" aria-hidden /> {n}
              </li>
            ))}
          </ul>
        </section>
      )}

      {Object.keys(filing.narrative_sections ?? {}).length > 0 && (
        <section className="mt-14">
          <h2 className="text-2xl font-semibold tracking-tight">How we got these numbers</h2>
          <div className="mt-3">
            {Object.entries(filing.narrative_sections!).map(([title, text]) => (
              <details key={title} className="group border-t border-line py-4">
                <summary className="flex cursor-pointer list-none items-center justify-between font-medium [&::-webkit-details-marker]:hidden">
                  {title}
                  <span aria-hidden className="text-xl font-light text-muted transition-transform duration-200 group-open:rotate-45">+</span>
                </summary>
                <p className="mt-3 max-w-2xl whitespace-pre-line text-muted">{text}</p>
              </details>
            ))}
          </div>
        </section>
      )}

      <section className="mt-14 flex flex-wrap items-center justify-between gap-4 border-t border-line pt-6">
        <p className="max-w-md text-sm text-muted">
          We delete these forms in {filing.expires_in_hours} {filing.expires_in_hours === 1 ? 'hour' : 'hours'} and
          cannot get them back. Until then, your passkey opens them again.
        </p>
        <div className="flex flex-wrap gap-2">
          {onEdit && (
            <button type="button" className="btn btn-quiet px-5" onClick={onEdit}>
              Change an answer
            </button>
          )}
          {confirming ? (
            <button type="button" className="btn bg-visa px-5 text-white" onClick={erase} onBlur={() => setConfirming(false)} autoFocus>
              Yes, delete everything
            </button>
          ) : (
            <button type="button" className="btn btn-quiet px-5" onClick={() => setConfirming(true)}>
              Delete my forms now
            </button>
          )}
        </div>
        {error && <p role="alert" className="w-full text-visa">{error}</p>}
      </section>
    </div>
  );
}

function PacketCard({ filingId, packet }: { filingId: string; packet: Packet }) {
  const { addressee, line2, city_state_zip } = packet.mailing_address;
  const owes = packet.amount > 0;
  return (
    <Glass as="li" radius={40} className="enter px-6 py-7 sm:px-10 sm:py-9">
      <div className="flex flex-wrap items-start justify-between gap-x-8 gap-y-5">
        <div>
          <h2 className="text-lg font-medium">{packet.title}</h2>
          <p className={`mt-1 font-semibold tracking-tight ${packet.amount ? 'text-5xl sm:text-6xl' : 'text-3xl sm:text-4xl'} ${owes ? 'text-visa' : 'text-pen'}`}>
            {packet.amount === 0 ? 'Nothing to pay' : money(Math.abs(packet.amount))}
          </p>
          {packet.amount !== 0 && (
            <p className="mt-1 text-muted">{owes ? 'to pay' : packet.id === 'fica_843' ? 'claimed back' : 'refund'}</p>
          )}
        </div>
        <a className="btn btn-primary" href={packetUrl(filingId, packet.id)} download>
          <ArrowDownToLine className="size-4.5" aria-hidden /> Download PDF
        </a>
      </div>
      <div className="mt-7 grid gap-7 border-t border-line pt-6 sm:grid-cols-[1fr_1.7fr]">
        <div>
          <h3 className="text-sm text-muted">Mail to</h3>
          <address className="mt-1.5 not-italic leading-relaxed">
            {addressee}
            <br />
            {line2}
            <br />
            {city_state_zip}
          </address>
          <h3 className="mt-5 text-sm text-muted">Forms inside</h3>
          <p className="mt-1.5">{packet.forms.map((f) => f.replace(/-(?=[A-Z]+$)/, f.startsWith('Schedule') ? ' ' : '-')).join(', ')}</p>
        </div>
        <div>
          <h3 className="text-sm text-muted">Before you mail it</h3>
          <ul className="mt-1.5 grid gap-2">
            {packet.checklist.map((item) => (
              <li key={item}>
                <label className="flex cursor-pointer gap-3">
                  <input type="checkbox" className="mt-1 size-4.5 shrink-0 cursor-pointer accent-pen" />
                  <span>{item}</span>
                </label>
              </li>
            ))}
          </ul>
        </div>
      </div>
    </Glass>
  );
}
