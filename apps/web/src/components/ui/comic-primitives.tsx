"use client";

import React, { useState } from "react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { KeyRound, Layers, Sparkles, X } from "lucide-react";
import { useWorkspace } from "@/components/workspace-context";

type ButtonVariant = "primary" | "secondary" | "gold" | "dark" | "ghost";

const BUTTON_STYLES: Record<ButtonVariant, string> = {
  primary: "bg-[#e63946] text-white hover:bg-[#d32f3c]",
  secondary: "bg-[#fffdf7] text-[#111111] hover:bg-[#f4efe4]",
  gold: "bg-[#ffb703] text-[#111111] hover:bg-[#f4aa00]",
  dark: "bg-[#111111] text-[#fffdf7] hover:bg-[#262626]",
  ghost: "bg-transparent text-[#111111] border-transparent shadow-none hover:bg-[#f4efe4]",
};

export interface ComicButtonProps extends React.ButtonHTMLAttributes&lt;HTMLButtonElement&gt; {
  variant?: ButtonVariant;
  compact?: boolean;
}

export function ComicButton({
  variant = "secondary",
  compact = false,
  className = "",
  type = "button",
  ...rest
}: ComicButtonProps) {
  const sizeClass = compact
    ? "min-h-[38px] px-3 py-1.5 text-xs"
    : "min-h-[44px] px-4 py-2 text-sm";
  const base =
    variant === "ghost"
      ? "rounded-lg font-semibold transition-colors"
      : "comic-btn rounded-lg font-semibold";
  return (
    <button
      type={type}
      className={`${base} inline-flex cursor-pointer items-center justify-center gap-2 disabled:cursor-not-allowed disabled:opacity-45 ${sizeClass} ${BUTTON_STYLES[variant]} ${className}`}
      {...rest}
    />
  );
}

export function ComicCard({
  children,
  className = "",
  quiet = false,
}: {
  children: React.ReactNode;
  className?: string;
  quiet?: boolean;
}) {
  const surface = quiet ? "studio-panel-quiet" : "studio-surface";
  return <section className={`${surface} rounded-xl ${className}`}>{children}&lt;/section&gt;;
}

type BadgeTone = "ink" | "gold" | "cyan" | "red" | "emerald" | "muted";

const BADGE_TONES: Record<BadgeTone, string> = {
  ink: "bg-[#111111] text-[#fffdf7] border-[#111111]",
  gold: "bg-[#ffb703]/25 text-[#78350f] border-[#d97706]",
  cyan: "bg-[#0096c7]/15 text-[#0369a1] border-[#0096c7]",
  red: "bg-[#e63946]/15 text-[#991b1b] border-[#e63946]",
  emerald: "bg-[#16a34a]/15 text-[#166534] border-[#16a34a]",
  muted: "bg-[#f4efe4] text-[#4a4a4a] border-[#111111]/20",
};

export function SpeechBadge({
  children,
  tone = "gold",
  className = "",
}: {
  children: React.ReactNode;
  tone?: BadgeTone;
  className?: string;
}) {
  return (
    <span
      className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-0.5 text-xs font-semibold ${BADGE_TONES[tone]} ${className}`}
    >
      {children}
    &lt;/span&gt;
  );
}

interface ErrorBoundaryState {
  hasError: boolean;
  message: string;
}

export class StudioErrorBoundary extends React.Component<
  { children: React.ReactNode },
  ErrorBoundaryState
> {
  state: ErrorBoundaryState = { hasError: false, message: "" };

  static getDerivedStateFromError(error: Error): ErrorBoundaryState {
    return { hasError: true, message: error.message || "Unexpected studio error." };
  }

  render() {
    if (!this.state.hasError) {
      return this.props.children;
    }
    return (
      <div className="mx-auto my-16 max-w-lg px-4">
        <ComicCard className="p-6">
          <SpeechBadge tone="red">Studio recovery</SpeechBadge>
          <h2 className="font-comic mt-3 text-2xl font-bold text-[#111111]">
            Something went off-panel
          </h2>
          <p className="mt-2 text-sm text-[#4a4a4a]">{this.state.message}</p>
          <div className="mt-5">
            <ComicButton
              variant="dark"
              onClick={() => this.setState({ hasError: false, message: "" })}
            >
              Reload studio view
            </ComicButton>
          </div>
        </ComicCard>
      </div>
    );
  }
}

function BrandEmblem() {
  return (
    <svg
      width="34"
      height="34"
      viewBox="0 0 36 36"
      fill="none"
      aria-hidden="true"
      className="shrink-0"
    >
      <rect x="1.5" y="1.5" width="33" height="33" rx="7" fill="#111111" />
      <rect x="5" y="5" width="12" height="12" rx="2" fill="#E63946" />
      <rect x="19" y="5" width="12" height="12" rx="2" fill="#FFB703" />
      <rect x="5" y="19" width="26" height="12" rx="2" fill="#FFFDF7" />
      <path d="M11 25H23" stroke="#111111" strokeWidth="2.2" strokeLinecap="round" />
    &lt;/svg&gt;
  );
}

export function ComicMasthead() {
  const pathname = usePathname();
  const { bearerToken, setBearerToken } = useWorkspace();
  const [open, setOpen] = useState(false);

  const isHome = pathname === "/";
  const isDemo = pathname === "/studio/demo";

  return (
    &lt;header className=&quot;sticky top-0 z-30 border-b-2 border-[#111111] bg-[#fffdf7]/95 backdrop-blur-md&quot;&gt;
      <div className="mx-auto flex h-14 max-w-7xl items-center justify-between gap-3 px-4 sm:px-6">
        <Link href="/" className="flex items-center gap-2.5">
          <BrandEmblem />
          <div className="leading-none">
            <span className="font-comic block text-xl font-bold tracking-tight text-[#111111]">
              ComixLab
            </span>
            <span className="block text-[11px] font-medium text-[#4a4a4a]">
              Comic studio
            </span>
          </div>
        </Link>

        <nav aria-label="Primary studio navigation" className="flex items-center gap-2">
          <Link
            href="/"
            className={`inline-flex min-h-[38px] items-center gap-1.5 rounded-lg px-3 text-xs font-semibold transition-colors ${
              isHome ? "bg-[#111111] text-[#fffdf7]" : "text-[#111111] hover:bg-[#f4efe4]"
            }`}
          >
            <Layers className="h-3.5 w-3.5" aria-hidden="true" />
            <span>Studio desk</span>
          </Link>
          <Link
            href="/studio/demo"
            className={`inline-flex min-h-[38px] items-center gap-1.5 rounded-lg px-3 text-xs font-semibold transition-colors ${
              isDemo
                ? "border-2 border-[#111111] bg-[#ffb703] text-[#111111]"
                : "bg-[#ffb703]/30 text-[#111111] hover:bg-[#ffb703]/50"
            }`}
          >
            <Sparkles className="h-3.5 w-3.5" aria-hidden="true" />
            <span>Demo issue</span>
          </Link>
          <button
            type="button"
            aria-expanded={open}
            aria-controls="api-auth-drawer"
            onClick={() => setOpen((prev) => !prev)}
            className="inline-flex min-h-[38px] cursor-pointer items-center gap-1.5 rounded-lg border border-[#111111]/25 bg-[#fffdf7] px-3 text-xs font-semibold text-[#111111] hover:bg-[#f4efe4]"
          >
            <KeyRound className="h-3.5 w-3.5 text-[#4a4a4a]" aria-hidden="true" />
            <span className="hidden sm:inline">{bearerToken ? "Token active" : "API auth"}</span>
          </button>
        </nav>
      </div>

      {open ? (
        <div id="api-auth-drawer" className="border-t border-[#111111]/15 bg-[#f4efe4] px-4 py-3 sm:px-6">
          <div className="mx-auto flex max-w-7xl flex-col gap-2 sm:flex-row sm:items-end sm:justify-between">
            <label className="block flex-1 text-xs font-semibold text-[#111111]">
              Bearer token (Clerk JWT)
              <input
                type="password"
                value={bearerToken}
                onChange={(e) => setBearerToken(e.target.value)}
                className="mt-1 w-full max-w-md rounded-lg border border-[#111111]/30 bg-white px-3 py-2 font-mono text-xs text-[#111111]"
                placeholder="Paste Clerk session JWT for live API calls"
              />
            </label>
            <button
              type="button"
              aria-label="Close API auth settings"
              onClick={() => setOpen(false)}
              className="inline-flex min-h-[36px] cursor-pointer items-center gap-1 rounded-lg px-2.5 text-xs font-semibold text-[#4a4a4a] hover:bg-black/5"
            >
              <X className="h-4 w-4" />
              <span>Done</span>
            </button>
          </div>
        </div>
      ) : null}
    &lt;/header&gt;
  );
}
