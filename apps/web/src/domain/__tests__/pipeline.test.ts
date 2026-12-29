import { describe, expect, it } from "vitest";
import {
  computePipelineProgress,
  formatBytes,
  isTerminalJobState,
  PIPELINE_STAGES,
  resolvePipelineSteps,
} from "@/domain/pipeline";

describe("pipeline domain helpers", () => {
  it("lists all 10 ComixLab pipeline stages in order", () => {
    expect(PIPELINE_STAGES).toHaveLength(10);
    expect(PIPELINE_STAGES[0]?.id).toBe("comixlab.media.validate");
    expect(PIPELINE_STAGES[9]?.id).toBe("comixlab.render.export");
  });

  it("maps stage runs and computes weighted progress accurately", () => {
    const steps = resolvePipelineSteps([
      {
        stage: "comixlab.media.validate",
        attempt: 1,
        status: "succeeded",
      },
      {
        stage: "comixlab.media.normalize",
        attempt: 1,
        status: "running",
      },
    ]);
    expect(steps[0]?.status).toBe("succeeded");
    expect(steps[1]?.status).toBe("running");
    expect(steps[2]?.status).toBe("pending");
    expect(computePipelineProgress(steps)).toBe(15);
  });

  it("identifies terminal job states and formats byte sizes", () => {
    expect(isTerminalJobState("succeeded")).toBe(true);
    expect(isTerminalJobState("failed")).toBe(true);
    expect(isTerminalJobState("running")).toBe(false);
    expect(formatBytes(512)).toBe("512 B");
    expect(formatBytes(2048)).toBe("2.0 KB");
    expect(formatBytes(5 * 1024 * 1024)).toBe("5.00 MB");
  });
});
