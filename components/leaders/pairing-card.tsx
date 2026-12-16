"use client";

/**
 * Pairing offer card: QR code + human code + expiry countdown + the LAN
 * addresses the phone can try. The QR payload contains only the single-use
 * code and the API base URL — never a reusable secret.
 */

import type { AddressCandidate, PairingOffer } from "@/lib/mirality-api";
import { clearPairingOffer } from "@/lib/leader-store";
import { X } from "lucide-react";
import QRCode from "qrcode";
import { useEffect, useState } from "react";

function useQrDataUrl(payload: string): string | null {
  const [dataUrl, setDataUrl] = useState<string | null>(null);
  useEffect(() => {
    let cancelled = false;
    void QRCode.toDataURL(payload, { margin: 1, width: 220 }).then((url) => {
      if (!cancelled) setDataUrl(url);
    });
    return () => {
      cancelled = true;
    };
  }, [payload]);
  return dataUrl;
}

function useCountdown(expiresAt: string): number {
  const [secondsLeft, setSecondsLeft] = useState(0);
  useEffect(() => {
    const tick = () =>
      setSecondsLeft(Math.max(0, Math.round((new Date(expiresAt).getTime() - Date.now()) / 1000)));
    tick();
    const timer = setInterval(tick, 1000);
    return () => clearInterval(timer);
  }, [expiresAt]);
  return secondsLeft;
}

export function PairingCard({ offer }: { offer: PairingOffer }) {
  const qr = useQrDataUrl(offer.pairing_payload);
  const secondsLeft = useCountdown(offer.expires_at);
  const expired = secondsLeft <= 0;

  return (
    <section className="rounded-2xl border border-border bg-surface p-5">
      <div className="flex items-center justify-between">
        <h2 className="text-sm font-semibold text-foreground">Pair a phone</h2>
        <button
          type="button"
          onClick={clearPairingOffer}
          aria-label="Dismiss pairing offer"
          className="rounded-lg p-1 text-muted transition-colors hover:bg-surface-2 hover:text-foreground"
        >
          <X className="size-4" aria-hidden="true" />
        </button>
      </div>

      <p className="mt-1 text-xs text-muted">
        {expired
          ? "This code has expired — generate a new one."
          : `Open Mirality Phone Leader on the phone and enter this code within ${secondsLeft}s.`}
      </p>

      <div className="mt-4 flex flex-col items-center gap-4 sm:flex-row sm:items-start">
        {qr && (
          // eslint-disable-next-line @next/next/no-img-element
          <img
            src={qr}
            alt="QR code containing the pairing code and backend address"
            className="rounded-xl border border-border bg-white p-2"
            width={220}
            height={220}
          />
        )}
        <div className="min-w-0 flex-1">
          <p className="text-center font-mono text-2xl font-bold tracking-[0.2em] text-foreground sm:text-left">
            {offer.code}
          </p>
          <div className="mt-4">
            <h3 className="text-[11px] font-semibold uppercase tracking-wide text-muted">
              Backend address for the phone
            </h3>
            <ul className="mt-1.5 space-y-1">
              {offer.address_candidates.map((candidate: AddressCandidate) => (
                <li key={candidate.address} className="font-mono text-xs text-foreground">
                  {candidate.address}
                  {candidate.note && (
                    <span className="ml-1.5 font-sans text-[10px] text-muted">— {candidate.note}</span>
                  )}
                </li>
              ))}
              {offer.address_candidates.length === 0 && (
                <li className="text-xs text-muted">
                  No LAN addresses detected — enter the PC address manually on the phone.
                </li>
              )}
            </ul>
          </div>
        </div>
      </div>
    </section>
  );
}
