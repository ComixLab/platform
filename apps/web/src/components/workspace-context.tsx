"use client";

import { createContext, useCallback, useContext, useMemo, useState } from "react";
import { DevTokenProvider } from "@/adapters/dev-token-provider";
import { getWebEnv } from "@/config/env";
import type { RequestContext } from "@/ports/api-port";

interface AuthContextValue {
  apiBaseUrl: string;
  devTokenEnabled: boolean;
  tokenActive: boolean;
  setToken: (value: string) => void;
  clearToken: () => void;
  /** Identity is stable for the app lifetime: changing the token must not remount screens. */
  toRequestContext: (signal?: AbortSignal) => RequestContext;
}

const AuthContext = createContext<AuthContextValue | null>(null);

export function WorkspaceProvider({ children }: { children: React.ReactNode }) {
  const env = getWebEnv();
  const [provider] = useState(() => new DevTokenProvider());
  const [tokenActive, setTokenActive] = useState(false);

  const setToken = useCallback(
    (value: string) => {
      provider.set(value);
      setTokenActive(provider.hasToken());
    },
    [provider],
  );

  const clearToken = useCallback(() => {
    provider.clear();
    setTokenActive(false);
  }, [provider]);

  const toRequestContext = useCallback(
    (signal?: AbortSignal): RequestContext => ({
      getToken: () => provider.getToken(),
      signal,
    }),
    [provider],
  );

  const value = useMemo<AuthContextValue>(
    () => ({
      apiBaseUrl: env.apiBaseUrl,
      devTokenEnabled: env.devTokenEnabled,
      tokenActive,
      setToken,
      clearToken,
      toRequestContext,
    }),
    [env.apiBaseUrl, env.devTokenEnabled, tokenActive, setToken, clearToken, toRequestContext],
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useWorkspace(): AuthContextValue {
  const ctx = useContext(AuthContext);
  if (!ctx) {
    throw new Error("useWorkspace must be used within WorkspaceProvider");
  }
  return ctx;
}
