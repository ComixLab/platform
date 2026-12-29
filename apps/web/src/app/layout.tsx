import type { Metadata } from "next";
import localFont from "next/font/local";
import { ComicMasthead, StudioErrorBoundary } from "@/components/ui/comic-primitives";
import { WorkspaceProvider } from "@/components/workspace-context";
import "./globals.css";

// Self-hosted OFL fonts (ADR-0019, docs/LICENSES.md); subset woff2 files live in src/fonts.
const comicNeue = localFont({
  src: [
    { path: "../fonts/comic-neue-400.woff2", weight: "400", style: "normal" },
    { path: "../fonts/comic-neue-700.woff2", weight: "700", style: "normal" },
  ],
  variable: "--font-comic-neue",
  display: "swap",
});

const baloo2 = localFont({
  src: "../fonts/baloo-2-500-700.woff2",
  weight: "500 700",
  variable: "--font-baloo-2",
  display: "swap",
});

const notoDevanagari = localFont({
  src: "../fonts/noto-sans-devanagari-400-700.woff2",
  weight: "400 700",
  variable: "--font-devanagari",
  display: "swap",
});

const inter = localFont({
  src: "../fonts/inter-400-700.woff2",
  weight: "400 700",
  variable: "--font-inter",
  display: "swap",
});

export const metadata: Metadata = {
  title: "ComixLab — Video-to-Comic Studio",
  description:
    "Turn videos into inked, print-ready comics with bilingual English, Hindi, and Hinglish speech bubbles.",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  const fontVars = [
    comicNeue.variable,
    baloo2.variable,
    notoDevanagari.variable,
    inter.variable,
  ].join(" ");

  return (
    <html lang="en" className={fontVars}>
      <body className="studio-desk-bg min-h-screen antialiased">
        <WorkspaceProvider>
          <ComicMasthead />
          <StudioErrorBoundary>
            <main className="mx-auto max-w-7xl px-4 py-6 sm:px-6">{children}</main>
          </StudioErrorBoundary>
        </WorkspaceProvider>
      </body>
    </html>
  );
}
