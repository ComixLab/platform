/**
 * Dev-only token provider: holds a pasted JWT in memory (never storage).
 * Stopgap until Clerk sign-in lands (see ADR 0018); gated by `devTokenEnabled`.
 */
import type { TokenProviderPort } from "@/ports/token-port";

export class DevTokenProvider implements TokenProviderPort {
  private token: string | undefined;

  set(value: string): void {
    this.token = value.trim() || undefined;
  }

  clear(): void {
    this.token = undefined;
  }

  hasToken(): boolean {
    return this.token !== undefined;
  }

  async getToken(): Promise<string | undefined> {
    return this.token;
  }
}
