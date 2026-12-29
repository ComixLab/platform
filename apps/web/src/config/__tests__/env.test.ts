import { describe, expect, it } from "vitest";
import { parseWebEnv } from "@/config/env";

describe("parseWebEnv", () => {
  it("defaults to localhost when unset", () => {
    expect(parseWebEnv({ nodeEnv: "development" }).apiBaseUrl).toBe("http://localhost:8000");
  });

  it("defaults to the same-origin /api proxy in production", () => {
    expect(parseWebEnv({ nodeEnv: "production" }).apiBaseUrl).toBe("/api");
  });

  it("accepts a same-origin path override and rejects junk", () => {
    expect(parseWebEnv({ apiUrl: "/api", nodeEnv: "production" }).apiBaseUrl).toBe("/api");
    expect(() => parseWebEnv({ apiUrl: "not a url" })).toThrow(/NEXT_PUBLIC_COMIXLAB_API_URL/);
  });

  it("fails loudly on an invalid API URL instead of falling back", () => {
    expect(() => parseWebEnv({ apiUrl: "[https://x](https://x)" })).toThrow(
      /NEXT_PUBLIC_COMIXLAB_API_URL/,
    );
  });

  it("enables the dev token box outside production only unless opted in", () => {
    expect(parseWebEnv({ nodeEnv: "development" }).devTokenEnabled).toBe(true);
    expect(parseWebEnv({ nodeEnv: "production" }).devTokenEnabled).toBe(false);
    expect(parseWebEnv({ nodeEnv: "production", devToken: "true" }).devTokenEnabled).toBe(true);
  });
});
