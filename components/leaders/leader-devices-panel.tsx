"use client";

import { LeaderList } from "@/components/leaders/leader-list";
import { PairingCard } from "@/components/leaders/pairing-card";
import { useLeaders } from "@/components/leaders/use-leaders";
import { requestPairingOffer } from "@/lib/leader-store";
import { Smartphone } from "lucide-react";

export function LeaderDevicesPanel() {
  const { offer, busy } = useLeaders();

  return (
    <div className="flex flex-col gap-6">
      {!offer && (
        <section className="rounded-2xl border border-border bg-surface p-5">
          <h2 className="text-sm font-semibold text-foreground">Add Phone Leader</h2>
          <p className="mt-1 text-xs text-muted">
            Generates a single-use code that expires in two minutes. Enter it in
            the Phone Leader app on the phone — or scan the QR code, which also
            carries the backend address.
          </p>
          <button
            type="button"
            disabled={busy}
            onClick={() => void requestPairingOffer()}
            className="mt-4 inline-flex items-center gap-1.5 rounded-lg bg-primary px-3 py-1.5 text-xs font-semibold text-primary-foreground transition-opacity hover:opacity-90 disabled:opacity-50"
          >
            <Smartphone className="size-3.5" aria-hidden="true" />
            {busy ? "Generating…" : "Generate pairing code"}
          </button>
        </section>
      )}
      {offer && <PairingCard offer={offer} />}
      <LeaderList />
    </div>
  );
}
