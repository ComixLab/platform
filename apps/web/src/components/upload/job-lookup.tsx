"use client";

import { useState } from "react";
import { useRouter } from "next/navigation";
import { Activity, BookOpenCheck, Search, Users } from "lucide-react";
import { ComicButton, ComicCard } from "@/components/ui/comic-primitives";

function AfterUploadCard() {
  return (
    <ComicCard quiet className="p-5">
      <h3 className="text-sm font-bold text-[#111111]">What happens after upload</h3>
      <ul className="mt-3 space-y-3 text-xs leading-relaxed text-[#4a4a4a]">
        <li className="flex items-start gap-2.5">
          <Activity className="mt-0.5 h-4 w-4 shrink-0 text-[#0096c7]" aria-hidden="true" />
          <span>
            <strong className="text-[#111111]">Stages 1–5:</strong> FFmpeg normalizes media,
            transcribes English, Hindi, or Hinglish audio, and clusters speakers.
          </span>
        </li>
        <li className="flex items-start gap-2.5">
          <Users className="mt-0.5 h-4 w-4 shrink-0 text-[#e63946]" aria-hidden="true" />
          <span>
            <strong className="text-[#111111]">Speaker confirmation:</strong> Name each detected
            voice once to unlock story generation and page layout.
          </span>
        </li>
        <li className="flex items-start gap-2.5">
          <BookOpenCheck className="mt-0.5 h-4 w-4 shrink-0 text-[#16a34a]" aria-hidden="true" />
          <span>
            <strong className="text-[#111111]">Studio & export:</strong> Refine speech bubbles on
            the live canvas and download 300 DPI PDF, PNG, and ZIP editions.
          </span>
        </li>
      </ul>
    </ComicCard>
  );
}

function JobIdInput({ value, onChange }: { value: string; onChange: (value: string) => void }) {
  return (
    <label className="block text-xs font-semibold text-[#111111]">
      Job ID
      <input
        type="text"
        value={value}
        onChange={(e) => onChange(e.target.value)}
        placeholder="job_01J..."
        className="mt-1.5 w-full rounded-lg border border-[#111111]/30 bg-white px-3 py-2.5 font-mono text-sm text-[#111111]"
      />
    </label>
  );
}

function JobIdForm({
  jobId,
  onChange,
  onOpen,
}: {
  jobId: string;
  onChange: (value: string) => void;
  onOpen: (prefix: "/jobs/" | "/studio/") => void;
}) {
  return (
    <form
      onSubmit={(e) => {
        e.preventDefault();
        onOpen("/jobs/");
      }}
      className="mt-4 space-y-3"
    >
      <JobIdInput value={jobId} onChange={onChange} />
      <div className="flex flex-wrap gap-2.5">
        <ComicButton type="submit" variant="dark" disabled={!jobId.trim()}>
          Track pipeline
        </ComicButton>
        <ComicButton
          variant="secondary"
          disabled={!jobId.trim()}
          onClick={() => onOpen("/studio/")}
        >
          Open studio
        </ComicButton>
      </div>
    </form>
  );
}

export function JobLookupCard() {
  const router = useRouter();
  const [jobId, setJobId] = useState("");

  function openRoute(prefix: "/jobs/" | "/studio/") {
    const clean = jobId.trim();
    if (!clean) {
      return;
    }
    router.push(`${prefix}${encodeURIComponent(clean)}`);
  }

  return (
    <div className="space-y-5">
      <ComicCard className="p-6">
        <div className="flex items-center gap-2">
          <Search className="h-5 w-5 text-[#0096c7]" aria-hidden="true" />
          <h2 className="font-comic text-2xl font-bold text-[#111111]">Resume an existing job</h2>
        </div>
        <p className="mt-1.5 text-sm leading-relaxed text-[#4a4a4a]">
          Enter a ComixLab job ID to inspect all ten pipeline stages, confirm speakers, or edit the
          composed comic pages.
        </p>

        <JobIdForm jobId={jobId} onChange={setJobId} onOpen={openRoute} />
      </ComicCard>

      <AfterUploadCard />
    </div>
  );
}
