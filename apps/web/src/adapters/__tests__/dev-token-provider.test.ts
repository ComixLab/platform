import { describe, expect, it } from "vitest";
import { DevTokenProvider } from "@/adapters/dev-token-provider";

describe("DevTokenProvider", () => {
  it("starts empty", async () => {
    const provider = new DevTokenProvider();
    expect(provider.hasToken()).toBe(false);
    expect(await provider.getToken()).toBeUndefined();
  });

  it("trims the pasted token", async () => {
    const provider = new DevTokenProvider();
    provider.set("  abc.def.ghi \n");
    expect(provider.hasToken()).toBe(true);
    expect(await provider.getToken()).toBe("abc.def.ghi");
  });

  it("treats blank input as no token", async () => {
    const provider = new DevTokenProvider();
    provider.set("tok");
    provider.set("   ");
    expect(provider.hasToken()).toBe(false);
    expect(await provider.getToken()).toBeUndefined();
  });

  it("replaces the token for getters created earlier", async () => {
    const provider = new DevTokenProvider();
    const getter = () => provider.getToken();
    provider.set("first");
    provider.set("second");
    expect(await getter()).toBe("second");
  });

  it("clears the token", async () => {
    const provider = new DevTokenProvider();
    provider.set("tok");
    provider.clear();
    expect(await provider.getToken()).toBeUndefined();
  });
});
