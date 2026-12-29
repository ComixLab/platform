"use client";

import { createContext, useCallback, useContext, useEffect, useMemo, useState } from "react";
import { getWebEnv } from "@/config/env";
import type { RequestContext } from "@/ports/api-port";

interface WorkspaceContextValue {
  workspaceId: string;
  bearerToken: string;
  apiBaseUrl: string;
  setWorkspaceId: (value: string) => void;
  setBearerToken: (value: string) => void;
  toRequestContext: (signal?: AbortSignal) => RequestContext;
}

const STORAGE_WS_KEY = "comixlab.workspace_id";
const STORAGE_TOKEN_KEY = "comixlab.bearer_token";

const WorkspaceContext = createContext<WorkspaceContextValue | null>(null);

export function WorkspaceProvider({ children }: { children: React.ReactNode }) {
  const env = getWebEnv();
  const [workspaceId, setWorkspaceIdState] = useState&lt;string&gt;(env.defaultWorkspaceId);
  const [bearerToken, setBearerTokenState] = useState&lt;string&gt;("");

  useEffect(() => {
    try {
      const savedWs = window.sessionStorage.getItem(STORAGE_WS_KEY);
      const savedToken = window.sessionStorage.getItem(STORAGE_TOKEN_KEY);
      if (savedWs) {
        setWorkspaceIdState(savedWs);
      }
      if (savedToken) {
        setBearerTokenState(savedToken);
      }
    } catch {
      // Ignore storage access failures in private/sandboxed browsing contexts.
    }
  }, []);

  const setWorkspaceId = useCallback((value: string) => {
    const clean = value.trim() || getWebEnv().defaultWorkspaceId;
    setWorkspaceIdState(clean);
    try {
      window.sessionStorage.setItem(STORAGE_WS_KEY, clean);
    } catch {
      // Ignore storage errors.
    }
  }, []);

  const setBearerToken = useCallback((value: string) => {
    const clean = value.trim();
    setBearerTokenState(clean);
    try {
      window.sessionStorage.setItem(STORAGE_TOKEN_KEY, clean);
    } catch {
      // Ignore storage errors.
    }
  }, []);

  const toRequestContext = useCallback(
    (signal?: AbortSignal): RequestContext => ({
      workspaceId,
      bearerToken: bearerToken || undefined,
      signal,
    }),
    [workspaceId, bearerToken],
  );

  const value = useMemo&lt;WorkspaceContextValue&gt;(
    () => ({
      workspaceId,
      bearerToken,
      apiBaseUrl: env.apiBaseUrl,
      setWorkspaceId,
      setBearerToken,
      toRequestContext,
    }),
    [workspaceId, bearerToken, env.apiBaseUrl, setWorkspaceId, setBearerToken, toRequestContext],
  );

  return <WorkspaceContext.Provider value={value}>{children}</WorkspaceContext.Provider>;
}

export function useWorkspace(): WorkspaceContextValue {
  const ctx = useContext(WorkspaceContext);
  if (!ctx) {
    throw new Error("useWorkspace must be used within WorkspaceProvider");
  }
  return ctx;
}
