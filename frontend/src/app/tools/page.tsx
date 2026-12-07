"use client";

import { useEffect, useState } from "react";
import { ToolManifest, api } from "@/lib/api";

export default function ToolsPage() {
  const [tools, setTools] = useState<ToolManifest[]>([]);
  const [error, setError] = useState("");

  useEffect(() => {
    api
      .tools()
      .then((data) => setTools(data.tools))
      .catch((err) => setError(err instanceof Error ? err.message : "Failed to load tools"));
  }, []);

  return (
    <section className="panel p-5">
      <h1 className="font-display text-2xl text-steel-50">Tools</h1>
      <p className="mt-1 text-sm text-steel-300">
        Tools the agent can call from chat.
      </p>

      {error && (
        <pre className="mt-4 overflow-x-auto rounded-lg border border-red-500/30 bg-red-500/10 p-3 text-xs text-red-200">
          {error}
        </pre>
      )}

      <div className="mt-5 grid gap-3 md:grid-cols-2">
        {tools.map((tool) => (
          <div key={tool.name} className="rounded-lg border border-steel-700 bg-steel-950/40 px-3 py-3">
            <p className="font-medium text-steel-50">{tool.name}</p>
            <p className="mt-1 text-xs text-steel-300">{tool.description}</p>
            <p className="mt-2 font-mono text-[11px] text-steel-500">
              {(tool.permissions || []).join(", ") || "no permissions listed"}
            </p>
          </div>
        ))}
        {!tools.length && !error && <p className="text-sm text-steel-400">Loading tools…</p>}
      </div>
    </section>
  );
}
