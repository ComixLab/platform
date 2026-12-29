import Link from "next/link";

export function HeroComicPreview() {
  return (
    &lt;Link
      href="/studio/demo"
      aria-label="Open interactive demo comic issue in the studio"
      className="group block focus-visible:outline-none"
    >
      <div className="studio-surface relative mx-auto max-w-[360px] rounded-lg p-3 transition-transform duration-150 group-hover:-translate-y-0.5">
        <div className="mb-2 flex items-center justify-between text-[11px] font-semibold text-[#4a4a4a]">
          <span className="font-comic font-bold text-[#111111]">Issue #01 — Bengaluru Monsoon</span>
          <span className="font-mono text-[10px]">A4 · 300 DPI</span>
        </div>

        <div className="grid grid-cols-2 gap-2">
          <div className="comic-halftone-subtle relative col-span-2 h-28 overflow-hidden rounded-sm border-2 border-[#111111] bg-gradient-to-br from-[#fde68a] via-[#fffbeb] to-[#fed7aa] p-2">
            <div className="inline-block border border-[#111111] bg-[#fff8dc] px-2 py-0.5 text-[10px] font-bold tracking-wide text-[#111111]">
              6:45 AM, INDIRANAGAR
            </div>
            <div className="font-devanagari absolute right-2 bottom-2 max-w-[68%] rounded-[18px] border-[1.5px] border-[#111111] bg-white px-2.5 py-1 text-[11px] leading-snug font-bold text-[#111111] shadow-[1.5px_1.5px_0_#111111]">
              नमस्ते! चाय तैयार है — पहला इश्यू निकालते हैं!
            </div>
          </div>

          <div className="comic-halftone-subtle relative h-24 overflow-hidden rounded-sm border-2 border-[#111111] bg-gradient-to-br from-[#bae6fd] to-[#f0f9ff] p-2">
            <div className="font-comic rounded-[14px] border-[1.5px] border-[#111111] bg-white px-2 py-1 text-[10px] leading-tight font-bold text-[#111111]">
              Did it ink all ten stages already?!
            </div>
          </div>

          <div className="comic-halftone-subtle relative h-24 overflow-hidden rounded-sm border-2 border-[#111111] bg-gradient-to-br from-[#fecdd3] to-[#fef08a] p-2">
            <span className="font-comic inline-block -rotate-6 rounded-sm border border-[#111111] bg-[#ffb703] px-1.5 py-0.5 text-xs font-bold text-[#111111]">
              WHOOSH!!
            </span>
            <div className="font-comic absolute right-1.5 bottom-1.5 left-1.5 rounded-[12px] border border-dashed border-[#111111] bg-white/95 px-2 py-1 text-[10px] leading-tight font-bold text-[#111111]">
              Print-ready PDF, bilkul crisp!
            </div>
          </div>
        </div>

        <div className="mt-2.5 flex items-center justify-between text-xs font-semibold text-[#0096c7]">
          <span>Click page to open in studio</span>
          <span className="font-mono text-[10px] text-[#4a4a4a]">3 panels</span>
        </div>
      </div>
    &lt;/Link&gt;
  );
}
