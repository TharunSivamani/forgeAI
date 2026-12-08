"use client";

import { Suspense, useEffect, useMemo, useRef, useState } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { API_URL, Message, ProjectTreeEntry, Session, api } from "@/lib/api";
import { ChatTranscript } from "@/components/ChatTranscript";
import { ConfirmDialog } from "@/components/ConfirmDialog";
import { Composer, PendingAttachment, ProfileOption } from "@/components/chat/Composer";
import { LiveReply } from "@/components/chat/LiveReply";
import { ProjectPanel, SessionFiles } from "@/components/chat/ProjectPanel";
import { Sidebar } from "@/components/chat/Sidebar";
import { useChatStream } from "@/hooks/useChatStream";
import { useUserId } from "@/lib/useUserId";

type ConfirmState =
  | { kind: "delete-chat"; sessionId: string; title: string }
  | { kind: "clear-all" }
  | null;

function ChatPageInner() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const requestedSession = searchParams.get("session");

  const [userId, setUserId] = useUserId();
  const [me, setMe] = useState<Awaited<ReturnType<typeof api.me>> | null>(null);
  const [unreachable, setUnreachable] = useState(false);
  const [bootAttempt, setBootAttempt] = useState(0);
  const [progress, setProgress] = useState("");
  const [sessions, setSessions] = useState<Session[]>([]);
  const [activeId, setActiveId] = useState<string | null>(null);
  const [messages, setMessages] = useState<Message[]>([]);
  const [input, setInput] = useState("");
  const [pending, setPending] = useState<PendingAttachment[]>([]);
  // Covers the work around the stream (creating the chat, uploading).
  const [sending, setSending] = useState(false);
  // Until the chat has loaded, a message would land in a new, empty one.
  const [booting, setBooting] = useState(true);
  const [filesOpen, setFilesOpen] = useState(false);
  const [projectPathInput, setProjectPathInput] = useState("");
  const [projectRoot, setProjectRoot] = useState<string | null>(null);
  const [projectTree, setProjectTree] = useState<ProjectTreeEntry[]>([]);
  const [previewPath, setPreviewPath] = useState<string | null>(null);
  const [previewContent, setPreviewContent] = useState<string | null>(null);
  const [sandboxLabel, setSandboxLabel] = useState("");
  const [llmProfiles, setLlmProfiles] = useState<ProfileOption[]>([]);
  const [activeProfile, setActiveProfile] = useState<string | null>(null);
  const [activeModel, setActiveModel] = useState("");
  const [profileModels, setProfileModels] = useState<string[]>([]);
  const [confirm, setConfirm] = useState<ConfirmState>(null);
  const [confirmBusy, setConfirmBusy] = useState(false);
  const [files, setFiles] = useState<SessionFiles | null>(null);
  const [sessionStats, setSessionStats] = useState<Record<string, number> | null>(null);
  const [error, setError] = useState("");
  const bottomRef = useRef<HTMLDivElement | null>(null);
  const searchRef = useRef<HTMLInputElement | null>(null);
  // Which chat is on screen, readable after an await.
  const activeIdRef = useRef<string | null>(null);
  activeIdRef.current = activeId;

  const activeSession = useMemo(
    () => sessions.find((item) => item.session_id === activeId) || null,
    [sessions, activeId],
  );

  const stream = useChatStream(userId, {
    onTitle: (sessionId, title) =>
      setSessions((prev) =>
        prev.map((item) => (item.session_id === sessionId ? { ...item, title } : item)),
      ),
    onFilesChanged: (sessionId) => {
      if (activeIdRef.current === sessionId) void refreshWorkspace(sessionId, userId);
    },
  });
  const busy = sending || stream.runningId !== null;

  const lastUserMessage = useMemo(() => {
    const found = [...messages]
      .reverse()
      .find((item) => item.role === "user" && !item.metadata?.compaction);
    return found && found.content !== "(attachment)" ? found.content : "";
  }, [messages]);

  async function refreshSessions(uid = userId) {
    const data = await api.sessions(uid);
    setSessions(data.sessions);
    return data.sessions;
  }

  async function loadProjectTree(sessionId: string, uid = userId) {
    try {
      const tree = await api.projectTree(sessionId, ".", 3, uid);
      setProjectRoot(tree.project_root);
      setProjectPathInput(tree.project_root);
      setProjectTree(tree.entries);
    } catch {
      setProjectTree([]);
    }
  }

  async function refreshWorkspace(sessionId: string, uid = userId) {
    try {
      const [fl, list] = await Promise.all([
        api.files(sessionId, uid),
        api.sessions(uid),
      ]);
      setFiles(fl);
      setSessions(list.sessions);
      const session = list.sessions.find((item) => item.session_id === sessionId);
      if (session?.project_root) {
        await loadProjectTree(sessionId, uid);
      }
    } catch {
      // best-effort live refresh
    }
  }

  async function loadLlmState() {
    const llm = await api.llmProfiles();
    setLlmProfiles(
      llm.profiles.map((item) => ({
        name: item.name,
        provider: item.provider,
        model: item.model,
        base_url: item.base_url,
      })),
    );
    setActiveProfile(llm.active);
    setActiveModel(llm.resolved.model || "");
    if (llm.active) {
      try {
        const models = await api.llmModels({
          provider: llm.resolved.provider,
          base_url: llm.resolved.base_url,
          profile: llm.active,
        });
        const list = models.models.slice();
        if (llm.resolved.model && !list.includes(llm.resolved.model)) {
          list.unshift(llm.resolved.model);
        }
        setProfileModels(list);
      } catch {
        setProfileModels(llm.resolved.model ? [llm.resolved.model] : []);
      }
    } else {
      setProfileModels(llm.resolved.model ? [llm.resolved.model] : []);
    }
  }

  async function loadSession(sessionId: string, uid = userId) {
    setActiveId(sessionId);
    activeIdRef.current = sessionId;
    setPreviewPath(null);
    setPreviewContent(null);
    const [msgs, fl, st, list] = await Promise.all([
      api.messages(sessionId, uid),
      api.files(sessionId, uid),
      api.sessionStats(sessionId, uid),
      api.sessions(uid),
    ]);
    setSessions(list.sessions);
    setMessages(msgs.messages);
    setFiles(fl);
    setSessionStats(st);
    const session = list.sessions.find((item) => item.session_id === sessionId);
    const root = session?.project_root || null;
    setProjectRoot(root);
    setProjectPathInput(root || "");
    if (root) {
      await loadProjectTree(sessionId, uid);
    } else {
      setProjectTree([]);
    }
    router.replace(`/?session=${sessionId}`, { scroll: false });
  }

  // Open by default only where the panel does not cover the chat.
  useEffect(() => {
    setFilesOpen(window.matchMedia("(min-width: 1280px)").matches);
  }, []);

  useEffect(() => {
    setBooting(true);
    setUnreachable(false);
    void (async () => {
      try {
        const profile = await api.me(userId);
        setMe(profile);
        try {
          const sandbox = await api.sandboxStatus(userId);
          setSandboxLabel(`${sandbox.effective}${sandbox.docker_available ? "" : " (no docker)"}`);
        } catch {
          setSandboxLabel("");
        }
        try {
          await loadLlmState();
        } catch {
          setLlmProfiles([]);
          setActiveProfile(null);
          setActiveModel("");
          setProfileModels([]);
        }
        const list = await refreshSessions(userId);
        const preferred =
          (requestedSession && list.find((item) => item.session_id === requestedSession)?.session_id) ||
          list[0]?.session_id;
        if (preferred) await loadSession(preferred, userId);
      } catch (err) {
        // fetch() rejects with TypeError when nothing is listening.
        if (err instanceof TypeError) setUnreachable(true);
        setError(err instanceof Error ? err.message : "Failed to boot UI");
      } finally {
        setBooting(false);
      }
    })();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [userId, bootAttempt]);

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages, sending, stream.thinking, stream.content, stream.tools]);

  useEffect(() => {
    function onKeyDown(event: KeyboardEvent) {
      if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "k") {
        event.preventDefault();
        searchRef.current?.focus();
      }
      // Escape in the search box or a dialog means "close", not "stop".
      if (event.key === "Escape" && !confirm && event.target !== searchRef.current) {
        void onStop();
      }
    }
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  });

  async function onNewChat() {
    const created = await api.createSession(
      "New chat",
      userId,
      projectPathInput.trim() || undefined,
    );
    await refreshSessions();
    await loadSession(created.session_id);
    clearPending();
  }

  async function onOpenProject() {
    const path = projectPathInput.trim();
    if (!path) {
      setError("Choose a project folder first");
      return;
    }
    setError("");
    try {
      let sessionId = activeId;
      if (!sessionId) {
        const created = await api.createSession(
          path.split(/[/\\]/).filter(Boolean).pop() || "Project",
          userId,
          path,
        );
        sessionId = created.session_id;
      } else {
        await api.setProject(sessionId, path, userId);
      }
      await refreshSessions();
      await loadSession(sessionId);
      setFilesOpen(true);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to open project");
    }
  }

  async function onBrowseProject() {
    setError("");
    try {
      const result = await api.browseFolder(userId);
      if (result.cancelled || !result.path) return;
      setProjectPathInput(result.path);
      let sessionId = activeId;
      if (!sessionId) {
        const created = await api.createSession(
          result.path.split(/[/\\]/).filter(Boolean).pop() || "Project",
          userId,
          result.path,
        );
        sessionId = created.session_id;
      } else {
        await api.setProject(sessionId, result.path, userId);
      }
      await refreshSessions();
      await loadSession(sessionId);
      setFilesOpen(true);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Folder picker failed");
    }
  }

  async function onSwitchProfile(name: string) {
    try {
      await api.activateLlmProfile(name);
      await loadLlmState();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to switch profile");
    }
  }

  async function onSwitchModel(model: string) {
    const profile = llmProfiles.find((item) => item.name === activeProfile);
    if (!profile) return;
    try {
      await api.saveLlmProfile({
        name: profile.name,
        provider: profile.provider,
        base_url: profile.base_url,
        model,
        activate: true,
      });
      setActiveModel(model);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to switch model");
    }
  }

  async function onPreviewFile(path: string) {
    if (!activeId) return;
    try {
      const file = await api.projectFile(activeId, path, userId);
      setPreviewPath(file.path);
      setPreviewContent(file.content);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Cannot preview file");
    }
  }

  async function resetActiveChatView() {
    setActiveId(null);
    setMessages([]);
    setFiles(null);
    setSessionStats(null);
    setProjectRoot(null);
    setProjectPathInput("");
    setProjectTree([]);
    setPreviewPath(null);
    setPreviewContent(null);
    router.replace("/", { scroll: false });
  }

  async function performDeleteChat(sessionId: string) {
    await api.deleteSession(sessionId, userId, true);
    const list = await refreshSessions();
    if (activeId === sessionId) {
      if (list[0]) {
        await loadSession(list[0].session_id);
      } else {
        await resetActiveChatView();
      }
    }
  }

  async function performClearAllChats() {
    if (busy) {
      await onStop();
    }
    await api.deleteAllSessions(userId, true);
    await refreshSessions();
    await resetActiveChatView();
    clearPending();
  }

  async function onConfirmAction() {
    if (!confirm) return;
    setConfirmBusy(true);
    setError("");
    try {
      if (confirm.kind === "delete-chat") {
        await performDeleteChat(confirm.sessionId);
      } else {
        await performClearAllChats();
      }
      setConfirm(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Action failed");
    } finally {
      setConfirmBusy(false);
    }
  }

  function clearPending() {
    setPending((prev) => {
      prev.forEach((item) => URL.revokeObjectURL(item.previewUrl));
      return [];
    });
  }

  async function reloadMessages(sessionId: string) {
    try {
      const data = await api.messages(sessionId, userId);
      if (activeIdRef.current === sessionId) setMessages(data.messages);
    } catch {
      // keep what is on screen
    }
  }

  async function onStop() {
    const sessionId = stream.runningId;
    if (!sessionId) return;
    await stream.stop();
    await reloadMessages(sessionId);
  }

  /** Send a turn and refresh everything it may have changed. */
  async function runTurn(sessionId: string, content: string, names: () => Promise<string[]>) {
    const result = await stream.run(sessionId, async (signal) =>
      api.chat(sessionId, content, userId, await names(), signal),
    );
    if (!result) return;
    if (activeIdRef.current === sessionId) {
      setMessages(result.messages);
      setSessionStats(result.stats);
      await refreshWorkspace(sessionId, userId);
    }
    await refreshSessions();
    setMe(await api.me(userId));
  }

  function showLocalMessage(content: string, attachments: PendingAttachment[]) {
    setMessages((prev) => [
      ...prev,
      {
        message_id: `local-${Date.now()}`,
        role: "user",
        content: content || "(attachment)",
        created_at: new Date().toISOString(),
        metadata: {
          attachments: attachments.map((item) => ({
            name: item.file.name,
            kind: item.file.type.startsWith("image/") ? "image" : "file",
            previewUrl: item.previewUrl,
          })),
        },
      },
    ]);
  }

  async function onSend() {
    const text = input.trim();
    const attachments = pending;
    if ((!text && !attachments.length) || busy || booting) return;

    setSending(true);
    setError("");
    let sessionId = activeId;
    try {
      if (!sessionId) {
        const created = await api.createSession(
          text.slice(0, 48) || attachments[0]?.file.name || "New chat",
          userId,
        );
        sessionId = created.session_id;
        await refreshSessions();
        setActiveId(sessionId);
        activeIdRef.current = sessionId;
        router.replace(`/?session=${sessionId}`, { scroll: false });
      }
      const id = sessionId;
      setInput("");
      setPending([]);
      showLocalMessage(text, attachments);
      await runTurn(id, text, async () => {
        const names: string[] = [];
        for (const [index, item] of attachments.entries()) {
          setProgress(`Uploading ${index + 1} of ${attachments.length}: ${item.file.name}`);
          names.push((await api.upload(id, item.file, userId, { attach: true })).filename);
        }
        setProgress("");
        return names;
      });
      attachments.forEach((item) => URL.revokeObjectURL(item.previewUrl));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Chat failed");
      // Give the message back so it is not lost.
      setInput(text);
      setPending(attachments);
      if (sessionId) await reloadMessages(sessionId);
    } finally {
      setProgress("");
      setSending(false);
    }
  }

  function onExport() {
    const data = { session: activeSession, exported_at: new Date().toISOString(), messages };
    const url = URL.createObjectURL(
      new Blob([JSON.stringify(data, null, 2)], { type: "application/json" }),
    );
    const link = document.createElement("a");
    link.href = url;
    link.download = `forge-chat-${activeId}.json`;
    link.click();
    URL.revokeObjectURL(url);
  }

  async function onRetry() {
    const sessionId = activeId;
    if (!sessionId || busy) return;
    setSending(true);
    setError("");
    let content = "";
    try {
      const last = await api.deleteLastTurn(sessionId, userId);
      content = last.content === "(attachment)" ? "" : last.content;
      await reloadMessages(sessionId);
      showLocalMessage(content, []);
      await runTurn(sessionId, content, async () => last.attachments);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Retry failed");
      if (content) setInput(content);
      await reloadMessages(sessionId);
    } finally {
      setSending(false);
    }
  }

  if (unreachable) {
    return (
      <div className="flex h-screen flex-col items-center justify-center gap-3 bg-[#0b0f14] px-6 text-center text-slate-300">
        <p className="font-display text-2xl">Cannot reach the ForgeAI API</p>
        <p className="text-sm text-slate-400">
          Start it with <code>forge webui</code>, or check NEXT_PUBLIC_API_URL ({API_URL}).
        </p>
        <button type="button" className="btn-forge" onClick={() => setBootAttempt((n) => n + 1)}>
          Try again
        </button>
      </div>
    );
  }

  return (
    <div className="flex h-screen overflow-hidden bg-[#0b0f14] text-slate-100">
      <Sidebar
        sessions={sessions}
        activeId={activeId}
        userId={userId}
        devIdentity={Boolean(me?.dev_identity)}
        userName={me?.name || "Local"}
        tokens={sessionStats?.total_tokens ?? me?.stats?.total_tokens}
        searchRef={searchRef}
        onNewChat={() => void onNewChat()}
        onSelect={(sessionId) => void loadSession(sessionId)}
        onDelete={(session) =>
          setConfirm({ kind: "delete-chat", sessionId: session.session_id, title: session.title })
        }
        onClearAll={() => setConfirm({ kind: "clear-all" })}
        onExport={activeId && messages.length ? onExport : undefined}
        onUserId={setUserId}
      />

      <main className="flex min-h-0 min-w-0 flex-1 flex-col overflow-hidden">
        <header className="flex shrink-0 items-center justify-between gap-4 border-b border-white/10 px-6 py-3">
          <div className="min-w-0 flex-1">
            <div className="flex items-center gap-3">
              <h1 className="truncate font-display text-lg text-slate-50">
                {activeSession?.title || "Chat"}
              </h1>
              {sandboxLabel && (
                <span className="hidden shrink-0 rounded border border-white/10 px-2 py-0.5 font-mono text-[10px] text-slate-500 sm:inline">
                  {sandboxLabel}
                </span>
              )}
            </div>
            <div className="mt-2 flex max-w-3xl gap-2">
              <input
                className="input-forge font-mono text-xs"
                value={projectPathInput}
                onChange={(e) => setProjectPathInput(e.target.value)}
                placeholder="Project folder path"
                title={projectPathInput || "Browse or paste a folder path"}
              />
              <button
                type="button"
                className="btn-ghost shrink-0"
                onClick={() => void onBrowseProject()}
                title="Open native folder picker"
              >
                Browse
              </button>
              <button
                type="button"
                className="btn-ghost shrink-0"
                onClick={() => void onOpenProject()}
                disabled={!projectPathInput.trim()}
                title="Bind the selected folder to this chat"
              >
                Open
              </button>
            </div>
          </div>
          <button
            type="button"
            className="btn-ghost inline-flex h-9 w-9 shrink-0 items-center justify-center p-0 text-base"
            onClick={() => setFilesOpen((value) => !value)}
            title={filesOpen ? "Hide project panel" : "Show project panel"}
            aria-label={filesOpen ? "Hide project panel" : "Show project panel"}
          >
            {filesOpen ? "⟩" : "⟨"}
          </button>
        </header>

        <div className="min-h-0 flex-1 space-y-4 overflow-y-auto px-6 py-6">
          <ChatTranscript
            messages={messages}
            sessionId={activeId}
            onRetry={busy ? undefined : () => void onRetry()}
          />
          {stream.runningId !== null && stream.runningId === activeId && (
            <LiveReply
              model={activeModel}
              thinking={stream.thinking}
              content={stream.content}
              tools={stream.tools}
              offline={stream.offline}
              onStop={() => void onStop()}
            />
          )}
          {!messages.length && !busy && (
            <div className="mx-auto mt-24 max-w-xl text-center text-slate-400">
              <p className="font-display text-3xl text-slate-200">Start with a project</p>
              <p className="mt-3 text-sm leading-relaxed">
                Choose a local folder to give the agent a working directory for reading, editing,
                and running commands. Conversation history is stored separately under FORGE_HOME.
              </p>
              <button
                type="button"
                className="btn-forge mt-6"
                onClick={() => void onBrowseProject()}
              >
                Browse for folder
              </button>
            </div>
          )}
          {previewPath && previewContent !== null && (
            <div className="max-w-3xl rounded-2xl border border-white/10 bg-black/30 px-4 py-3">
              <div className="mb-2 flex items-center justify-between gap-2">
                <p className="truncate font-mono text-[11px] text-slate-400">{previewPath}</p>
                <button
                  type="button"
                  className="text-xs text-slate-500 hover:text-slate-200"
                  onClick={() => {
                    setPreviewPath(null);
                    setPreviewContent(null);
                  }}
                >
                  Close
                </button>
              </div>
              <pre className="max-h-80 overflow-auto whitespace-pre-wrap font-mono text-[12px] text-slate-200">
                {previewContent}
              </pre>
            </div>
          )}
          <div ref={bottomRef} />
        </div>

        <Composer
          input={input}
          pending={pending}
          busy={busy}
          loading={booting}
          progress={progress}
          error={error}
          lastMessage={lastUserMessage}
          profiles={llmProfiles}
          activeProfile={activeProfile}
          activeModel={activeModel}
          models={profileModels}
          onInput={setInput}
          onPending={setPending}
          onError={setError}
          onSend={() => void onSend()}
          onStop={() => void onStop()}
          onSwitchProfile={(name) => void onSwitchProfile(name)}
          onSwitchModel={(model) => void onSwitchModel(model)}
        />
      </main>

      <ProjectPanel
        open={filesOpen}
        projectRoot={projectRoot}
        tree={projectTree}
        files={files}
        onToggle={setFilesOpen}
        onRefresh={activeId ? () => void loadProjectTree(activeId, userId) : undefined}
        onPreview={(path) => void onPreviewFile(path)}
      />

      <ConfirmDialog
        open={confirm !== null}
        title={
          confirm?.kind === "clear-all"
            ? "Clear all chats?"
            : "Delete this chat?"
        }
        description={
          confirm?.kind === "clear-all"
            ? "This removes every chat session, uploads, and workspace files. Artifacts are kept and stay available on the Artifacts page."
            : `“${confirm?.kind === "delete-chat" ? confirm.title : "Chat"}” will be deleted. Uploads and workspace files for this chat go away; artifacts are kept.`
        }
        confirmLabel={confirm?.kind === "clear-all" ? "Clear all" : "Delete chat"}
        cancelLabel="Cancel"
        danger
        busy={confirmBusy}
        onCancel={() => {
          if (!confirmBusy) setConfirm(null);
        }}
        onConfirm={() => void onConfirmAction()}
      />
    </div>
  );
}

export default function HomePage() {
  return (
    <Suspense fallback={<div className="flex h-screen items-center justify-center text-slate-400">Loading…</div>}>
      <ChatPageInner />
    </Suspense>
  );
}
