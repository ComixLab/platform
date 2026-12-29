/**
 * Port for obtaining the caller's API bearer token.
 * Adapters must return a fresh token on every call and never persist it.
 */
export interface TokenProviderPort {
  getToken(): Promise<string | undefined>;
}
