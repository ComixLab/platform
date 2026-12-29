import type { PublicationPageDTO } from "@comixlab/schemas";
import { ComicCard } from "@/components/ui/comic-primitives";

export function PageStrip({
  pages,
  activePageNumber,
  onSelect,
}: {
  pages: PublicationPageDTO[];
  activePageNumber: number;
  onSelect: (pageNumber: number) => void;
}) {
  return (
    <ComicCard className="p-3">
      <p className="text-xs font-bold text-[#111111]">Pages ({pages.length})</p>
      <div className="mt-2.5 flex gap-2 overflow-x-auto lg:flex-col">
        {pages.map((page) => {
          const tone =
            page.page_number === activePageNumber
              ? "border-[#111111] bg-[#ffb703]/35 text-[#111111]"
              : "border-[#111111]/15 bg-[#f4efe4] hover:border-[#111111]/50";
          return (
            <button
              key={page.page_number}
              type="button"
              aria-pressed={page.page_number === activePageNumber}
              onClick={() => onSelect(page.page_number)}
              className={`comic-page-strip-item min-h-[44px] min-w-[96px] cursor-pointer rounded-lg border-2 p-2.5 text-left transition-colors ${tone}`}
            >
              <span className="block text-xs font-bold">Page {page.page_number}</span>
              <span className="font-mono text-[10px] text-[#4a4a4a]">{page.panels.length} panels</span>
            </button>
          );
        })}
      </div>
    </ComicCard>
  );
}
