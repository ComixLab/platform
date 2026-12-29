"use client";

import { useState } from "react";
import { X } from "lucide-react";
import { useWorkspace } from "@/components/workspace-context";

function TokenField({
  draft,
  onChange,
  tokenActive,
}: {
  draft: string;
  onChange: (value: string) => void;
  tokenActive: boolean;
}) {
  return (
    <label className="block flex-1 text-xs font-semibold text-[#111111]">
      Bearer token (Clerk JWT) — dev only
      <input
        type="password"
        value={draft}
        onChange={(e) => onChange(e.target.value)}
        autoComplete="off"
        className="mt-1 w-full max-w-md rounded-lg border border-[#111111]/30 bg-white px-3 py-2 font-mono text-xs text-[#111111]"
        placeholder={tokenActive ? "Token active (paste to replace)" : "Paste Clerk session JWT"}
      />
      <span className="mt-1 block font-normal text-[#4a4a4a]">
        Kept in memory only and lost on reload. JWTs expire in about a minute; real Clerk
        sign-in arrives in a later release.
      </span>
    </label>
  );
}

function DrawerActions({
  canApply,
  tokenActive,
  onClear,
  onClose,
}: {
  canApply: boolean;
  tokenActive: boolean;
  onClear: () => void;
  onClose: () => void;
}) {
  return (
    <div className="flex items-center gap-1.5">
      <button
        type="submit"
        disabled={!canApply}
        className="inline-flex min-h-[44px] min-w-[44px] cursor-pointer items-center rounded-lg border border-[#111111] bg-[#111111] px-3 text-xs font-semibold text-[#fffdf7] disabled:cursor-not-allowed disabled:opacity-50"
      >
        Use token
      </button>
      <button
        type="button"
        onClick={onClear}
        disabled={!tokenActive}
        className="inline-flex min-h-[44px] min-w-[44px] cursor-pointer items-center rounded-lg px-2.5 text-xs font-semibold text-[#4a4a4a] hover:bg-black/5 disabled:opacity-50"
      >
        Clear
      </button>
      <button
        type="button"
        aria-label="Close API auth settings"
        onClick={onClose}
        className="inline-flex min-h-[44px] min-w-[44px] cursor-pointer items-center gap-1 rounded-lg px-2.5 text-xs font-semibold text-[#4a4a4a] hover:bg-black/5"
      >
        <X className="h-4 w-4" />
        <span>Done</span>
      </button>
    </div>
  );
}

/**
 * Dev-only bearer-token box (Clerk sign-in is a later PR, see ADR 0018).
 * The token is kept in memory only and applied on submit, never per keystroke.
 */
export function DevTokenDrawer({ onClose }: { onClose: () => void }) {
  const { tokenActive, setToken, clearToken } = useWorkspace();
  const [draft, setDraft] = useState("");

  function handleApply(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setToken(draft);
    setDraft("");
  }

  return (
    <div id="api-auth-drawer" className="border-t border-[#111111]/15 bg-[#f4efe4] px-4 py-3 sm:px-6">
      <form
        onSubmit={handleApply}
        className="mx-auto flex max-w-7xl flex-col gap-2 sm:flex-row sm:items-end sm:justify-between"
      >
        <TokenField draft={draft} onChange={setDraft} tokenActive={tokenActive} />
        <DrawerActions
          canApply={Boolean(draft.trim())}
          tokenActive={tokenActive}
          onClear={clearToken}
          onClose={onClose}
        />
      </form>
    </div>
  );
}
