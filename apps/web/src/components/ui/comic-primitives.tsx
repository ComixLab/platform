"use client";

import React, { useState } from "react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { KeyRound, Layers, Sparkles } from "lucide-react";
import { DevTokenDrawer } from "@/components/ui/dev-token-drawer";
import { useWorkspace } from "@/components/workspace-context";

type ButtonVariant = "primary" | "secondary" | "gold" | "dark" | "ghost";

const BUTTON_STYLES: Record<ButtonVariant, string> = {
  primary: "bg-[#c9182b] text-white hover:bg-[#a8141f]",
  secondary: "bg-[#fffdf7] text-[#111111] hover:bg-[#f4efe4]",
  gold: "bg-[#ffb703] text-[#111111] hover:bg-[#f4aa00]",
  dark: "bg-[#111111] text-[#fffdf7] hover:bg-[#262626]",
  ghost: "bg-transparent text-[#111111] border-transparent shadow-none hover:bg-[#f4efe4]",
};

export interface ComicButtonProps extends React.ButtonHTMLAttributes<HTMLButtonElement> {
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
    ? "min-h-[44px] min-w-[44px] px-3 py-1.5 text-xs"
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
  return <section className={`${surface} rounded-xl ${className}`}>{children}</section>;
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
    </span>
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
    </svg>
  );
}

function MastheadBrand() {
  return (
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
  );
}

function AuthToggle({ open, onToggle }: { open: boolean; onToggle: () => void }) {
  const { tokenActive } = useWorkspace();
  return (
    <button
      type="button"
      aria-expanded={open}
      aria-controls="api-auth-drawer"
      aria-label={tokenActive ? "API token active" : "API auth"}
      onClick={onToggle}
      className="inline-flex min-h-[44px] min-w-[44px] cursor-pointer items-center gap-1.5 rounded-lg border border-[#111111]/25 bg-[#fffdf7] px-3 text-xs font-semibold text-[#111111] hover:bg-[#f4efe4]"
    >
      <KeyRound className="h-3.5 w-3.5 text-[#4a4a4a]" aria-hidden="true" />
      <span className="hidden sm:inline">{tokenActive ? "Token active" : "API auth"}</span>
    </button>
  );
}

function MastheadNav({
  pathname,
  open,
  onToggle,
}: {
  pathname: string | null;
  open: boolean;
  onToggle: () => void;
}) {
  const { devTokenEnabled } = useWorkspace();
  const isHome = pathname === "/";
  const isDemo = pathname === "/studio/demo";
  return (
    <nav aria-label="Primary studio navigation" className="flex items-center gap-2">
      <Link
        href="/"
        className={`inline-flex min-h-[44px] min-w-[44px] items-center gap-1.5 rounded-lg px-3 text-xs font-semibold transition-colors ${
          isHome ? "bg-[#111111] text-[#fffdf7]" : "text-[#111111] hover:bg-[#f4efe4]"
        }`}
      >
        <Layers className="h-3.5 w-3.5" aria-hidden="true" />
        <span>Studio desk</span>
      </Link>
      <Link
        href="/studio/demo"
        className={`inline-flex min-h-[44px] min-w-[44px] items-center gap-1.5 rounded-lg px-3 text-xs font-semibold transition-colors ${
          isDemo
            ? "border-2 border-[#111111] bg-[#ffb703] text-[#111111]"
            : "bg-[#ffb703]/30 text-[#111111] hover:bg-[#ffb703]/50"
        }`}
      >
        <Sparkles className="h-3.5 w-3.5" aria-hidden="true" />
        <span>Demo issue</span>
      </Link>
      {devTokenEnabled ? <AuthToggle open={open} onToggle={onToggle} /> : null}
    </nav>
  );
}

export function ComicMasthead() {
  const pathname = usePathname();
  const { devTokenEnabled } = useWorkspace();
  const [open, setOpen] = useState(false);

  return (
    <header className="sticky top-0 z-30 border-b-2 border-[#111111] bg-[#fffdf7]/95 backdrop-blur-md">
      <div className="mx-auto flex min-h-14 max-w-7xl flex-wrap items-center justify-between gap-x-3 gap-y-1 px-4 py-1.5 sm:px-6">
        <MastheadBrand />

        <MastheadNav pathname={pathname} open={open} onToggle={() => setOpen((prev) => !prev)} />
      </div>

      {devTokenEnabled && open ? <DevTokenDrawer onClose={() => setOpen(false)} /> : null}
    </header>
  );
}
