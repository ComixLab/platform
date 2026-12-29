import Link from "next/link";
import { Sparkles } from "lucide-react";
import { ComicCard } from "@/components/ui/comic-primitives";
import { ComicUploader } from "@/components/upload/comic-uploader";
import { HeroComicPreview } from "@/components/upload/hero-comic-preview";
import { JobLookupCard } from "@/components/upload/job-lookup";

export default function HomePage() {
  return (
    &lt;div className=&quot;space-y-8&quot;&gt;
      <ComicCard className="overflow-hidden p-6 sm:p-8 lg:p-10">
        <div className="grid items-center gap-8 lg:grid-cols-12">
          <div className="space-y-4 lg:col-span-7">
            <h1 className="font-comic text-4xl leading-[1.08] font-bold tracking-tight text-[#111111] sm:text-5xl">
              Turn raw video into inked, print-ready comics.
            </h1>
            <p className="max-w-xl text-base leading-relaxed text-[#4a4a4a]">
              Upload a clip straight to R2, confirm your speakers once at Stage 5, and refine every
              English, Hindi, or Hinglish speech bubble on a live canvas before exporting 300 DPI
              PDF, PNG, and ZIP editions.
            </p>
            <div className="flex flex-wrap items-center gap-3 pt-2">
              <Link
                href="/studio/demo"
                className="comic-btn inline-flex min-h-[46px] items-center gap-2 rounded-lg bg-[#ffb703] px-5 text-sm font-bold text-[#111111]"
              >
                <Sparkles className="h-4 w-4" aria-hidden="true" />
                <span>Open interactive demo studio</span>
              </Link>
              <a
                href="#upload-desk"
                className="inline-flex min-h-[46px] items-center rounded-lg border border-[#111111]/25 bg-[#fffdf7] px-4 text-sm font-semibold text-[#111111] hover:bg-[#f4efe4]"
              >
                Upload a video
              </a>
            </div>
          </div>

          <div className="lg:col-span-5">
            <HeroComicPreview />
          </div>
        </div>
      </ComicCard>

      <div id="upload-desk" className="grid gap-6 lg:grid-cols-12">
        <div className="lg:col-span-7">
          <ComicUploader />
        </div>
        <div className="lg:col-span-5">
          <JobLookupCard />
        </div>
      </div>
    &lt;/div&gt;
  );
}
