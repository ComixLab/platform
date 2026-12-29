import type { Metadata } from "next";
import { Baloo_2, Comic_Neue, Inter, Noto_Sans_Devanagari } from "next/font/google";
import { ComicMasthead, StudioErrorBoundary } from "@/components/ui/comic-primitives";
import { WorkspaceProvider } from "@/components/workspace-context";
import "./globals.css";

const comicNeue = Comic_Neue({
  weight: ["400", "700"],
  subsets: ["latin"],
  variable: "--font-comic-neue",
  display: "swap",
});

const baloo2 = Baloo_2({
  weight: ["500", "700"],
  subsets: ["latin", "devanagari"],
  variable: "--font-baloo-2",
  display: "swap",
});

const notoDevanagari = Noto_Sans_Devanagari({
  weight: ["400", "700"],
  subsets: ["devanagari"],
  variable: "--font-devanagari",
  display: "swap",
});

const inter = Inter({
  subsets: ["latin"],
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
    &lt;html lang=&quot;en&quot; className={fontVars}&gt;
      <body className="studio-desk-bg min-h-screen antialiased">
        <WorkspaceProvider>
          <ComicMasthead />
          <StudioErrorBoundary>
            <main className="mx-auto max-w-7xl px-4 py-6 sm:px-6">{children}</main>
          </StudioErrorBoundary>
        </WorkspaceProvider>
      </body>
    &lt;/html&gt;
  );
}
