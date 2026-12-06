"use client";

import { useEffect, useState } from "react";
import { API_BASE, apiGet, type Readiness, type SystemInfo } from "@/lib/api";

type State =
  | { kind: "loading" }
  | { kind: "error"; message: string }
  | { kind: "ok"; info: SystemInfo; ready: Readiness };

export function BackendStatus() {
  const [state, setState] = useState<State>({ kind: "loading" });

  useEffect(() => {
    const ctrl = new AbortController();
    Promise.all([
      apiGet<SystemInfo>("/api/v1/info", ctrl.signal),
      apiGet<Readiness>("/ready", ctrl.signal),
    ])
      .then(([info, ready]) => setState({ kind: "ok", info, ready }))
      .catch((e: unknown) => {
        if (ctrl.signal.aborted) return;
        setState({
          kind: "error",
          message: e instanceof Error ? e.message : "Backend unreachable",
        });
      });
    return () => ctrl.abort();
  }, []);

  if (state.kind === "loading") return <p className="text-sm text-zinc-500">Contacting backend…</p>;
  if (state.kind === "error")
    return (
      <p role="alert" className="rounded border border-red-300 bg-red-50 p-3 text-sm text-red-800">
        Backend unreachable at {API_BASE}: {state.message}
      </p>
    );

  const dbUp = state.ready.database === "up";
  return (
    <dl className="grid grid-cols-2 gap-x-6 gap-y-2 text-sm">
      <dt className="text-zinc-500">Environment</dt>
      <dd className="font-mono">{state.info.environment}</dd>
      <dt className="text-zinc-500">LLM provider</dt>
      <dd className="font-mono">{state.info.llm_provider}</dd>
      <dt className="text-zinc-500">Database</dt>
      <dd className={dbUp ? "text-emerald-700" : "text-red-700"}>{dbUp ? "up" : "down"}</dd>
    </dl>
  );
}
