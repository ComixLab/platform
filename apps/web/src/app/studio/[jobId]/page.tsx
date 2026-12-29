import { ComicStudio } from "@/components/studio/comic-studio";

export default async function StudioPage({
  params,
}: {
  params: Promise<{ jobId: string }>;
}) {
  const { jobId } = await params;
  return &lt;ComicStudio jobId={decodeURIComponent(jobId)} /&gt;;
}
