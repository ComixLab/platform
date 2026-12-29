import { PipelineBoard } from "@/components/jobs/pipeline-board";

export default async function JobDetailPage({
  params,
}: {
  params: Promise<{ jobId: string }>;
}) {
  const { jobId } = await params;
  return &lt;PipelineBoard jobId={decodeURIComponent(jobId)} /&gt;;
}
