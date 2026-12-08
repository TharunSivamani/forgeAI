"use client";

import { Suspense, useEffect, useMemo, useRef, useState } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { API_URL, Message, Session, api } from "@/lib/api";
import { ChatTranscript } from "@/components/ChatTranscript";
import { ConfirmDialog } from "@/components/ConfirmDialog";
import { Composer, PendingAttachment } from "@/components/chat/Composer";
import { ApprovalAnswer } from "@/components/chat/ApprovalCard";
import { ContextRing } from "@/components/chat/ContextRing";
import { LiveReply } from "@/components/chat/LiveReply";
import { ModelChip, ProfileOption } from "@/components/chat/ModelChip";
import { ProjectPanel, SessionFiles } from "@/components/chat/ProjectPanel";
import { Sidebar } from "@/components/chat/Sidebar";
import { TopBar } from "@/components/chat/TopBar";
import { useChatStream } from "@/hooks/useChatStream";
import { ModelCatalog, bareModelId, pushRecent, resolveChatModel } from "@/lib/models";
import { folderName } from "@/lib/sessions";
import { extractToolActivity } from "@/lib/tools";
import { useUserId } from "@/lib/useUserId";

const RECENT_MODELS_KEY = "forgeai.recentModels";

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
  const [projectRoot, setProjectRoot] = useState<string | null>(null);
  // Bumped when files may have changed, so the explorer re-reads its open folders.
  const [treeVersion, setTreeVersion] = useState(0);
  const [previewPath, setPreviewPath] = useState<string | null>(null);
  const [previewContent, setPreviewContent] = useState<string | null>(null);
  const [sandboxLabel, setSandboxLabel] = useState("");
  const [llmProfiles, setLlmProfiles] = useState<ProfileOption[]>([]);
  const [activeProfile, setActiveProfile] = useState<string | null>(null);
  // The profile's model; a chat may be pinned to another (see effectiveModel).
  const [profileModel, setProfileModel] = useState("");
  const [catalog, setCatalog] = useState<ModelCatalog | null>(null);
  const [catalogLoading, setCatalogLoading] = useState(false);
  // Chosen before the first message, when there is no chat to pin yet.
  const [pendingModel, setPendingModel] = useState<string | null>(null);
  const [recentModels, setRecentModels] = useState<string[]>([]);
  // The folder ForgeAI was started from; new chats open there.
  const [defaultRoot, setDefaultRoot] = useState<string | null>(null);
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

  const toolActivity = useMemo(() => extractToolActivity(messages), [messages]);
  const pin = activeSession ? activeSession.model_override : pendingModel;
  const { model: effectiveModel, unavailable: unavailablePin } = resolveChatModel({
    pinned: pin,
    profileModel,
    catalog,
    activeProfile,
  });
  const pinned = Boolean(pin);
  const contextWindow =
    catalog?.models.find((item) => item.id === effectiveModel)?.context_window ?? null;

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

  async function refreshWorkspace(sessionId: string, uid = userId) {
    try {
      const [fl, list] = await Promise.all([
        api.files(sessionId, uid),
        api.sessions(uid),
      ]);
      setFiles(fl);
      setSessions(list.sessions);
      const session = list.sessions.find((item) => item.session_id === sessionId);
      if (session?.project_root) setTreeVersion((value) => value + 1);
    } catch {
      // best-effort live refresh
    }
  }

  async function loadCatalog(refresh = false) {
    setCatalogLoading(true);
    try {
      setCatalog(await api.models({ refresh }));
    } catch (err) {
      // Keep any list we already have, and say that it may be out of date.
      const message = err instanceof Error ? err.message : "Could not load models";
      setCatalog((prev) => (prev ? { ...prev, stale: true, error: message } : null));
    } finally {
      setCatalogLoading(false);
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
    setProfileModel(bareModelId(llm.resolved.model));
    await loadCatalog();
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
    router.replace(`/?session=${sessionId}`, { scroll: false });
  }

  // Open only where the panel sits beside the chat; below that it is an overlay, so it
  // closes when the window gets narrow instead of covering the conversation.
  useEffect(() => {
    const wide = window.matchMedia("(min-width: 1280px)");
    setFilesOpen(wide.matches);
    const onChange = (event: MediaQueryListEvent) => setFilesOpen(event.matches);
    wide.addEventListener("change", onChange);
    return () => wide.removeEventListener("change", onChange);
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
          setDefaultRoot((await api.systemDefaults()).project_root);
        } catch {
          setDefaultRoot(null);
        }
        try {
          setRecentModels(JSON.parse(localStorage.getItem(RECENT_MODELS_KEY) || "[]"));
        } catch {
          setRecentModels([]);
        }
        try {
          await loadLlmState();
        } catch {
          setLlmProfiles([]);
          setActiveProfile(null);
          setProfileModel("");
          setCatalog(null);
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
    // Same folder as the chat on screen; a fresh chat otherwise gets the server's default.
    const created = await api.createSession("New chat", userId, projectRoot || undefined);
    setPendingModel(null);
    await refreshSessions();
    await loadSession(created.session_id);
    clearPending();
  }

  /** Bind `path` to the chat on screen, or start a chat in it. */
  async function openProject(path: string) {
    setError("");
    try {
      let sessionId = activeId;
      if (!sessionId) {
        sessionId = (await api.createSession("New chat", userId, path)).session_id;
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
      await openProject(result.path);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Folder picker failed");
    }
  }

  async function onRename(title: string) {
    if (!activeId) return;
    try {
      const updated = await api.updateSession(activeId, { title }, userId);
      setSessions((prev) =>
        prev.map((item) =>
          item.session_id === activeId ? { ...item, title: updated.title } : item,
        ),
      );
    } catch (err) {
      setError(err instanceof Error ? err.message : "Rename failed");
    }
  }

  async function onSwitchProfile(name: string) {
    if (name === activeProfile) return;
    try {
      const result = await api.activateLlmProfile(name);
      // Update in place so the composer stays put; the model list follows in the
      // background and the old one stays on screen until the new one arrives.
      setActiveProfile(result.active);
      setProfileModel(bareModelId(result.resolved.model));
      void loadCatalog();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to switch profile");
    }
  }

  /** Pin the model for this chat (or, before the first message, for the chat to come). */
  async function onSelectModel(model: string) {
    setRecentModels((prev) => {
      const next = pushRecent(prev, model);
      localStorage.setItem(RECENT_MODELS_KEY, JSON.stringify(next));
      return next;
    });
    await setChatModel(model);
  }

  async function setChatModel(model: string | null) {
    if (!activeId) {
      setPendingModel(model);
      return;
    }
    try {
      const updated = await api.updateSession(activeId, { model: model ?? "" }, userId);
      setSessions((prev) =>
        prev.map((item) =>
          item.session_id === activeId
            ? { ...item, model_override: updated.model_override }
            : item,
        ),
      );
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to change model");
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

  /** Pass the user's answer to the tool call that is waiting for it. */
  async function onAnswerApproval(callId: string, answer: ApprovalAnswer) {
    const sessionId = stream.runningId;
    if (!sessionId) return;
    try {
      await api.decideApproval(sessionId, callId, answer, userId);
      stream.answered(callId);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not send your answer");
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
        // The server names the chat from this first message ("New chat" is its cue).
        const created = await api.createSession("New chat", userId);
        sessionId = created.session_id;
        if (pendingModel) {
          await api.updateSession(sessionId, { model: pendingModel }, userId);
          setPendingModel(null);
        }
        await refreshSessions();
        setActiveId(sessionId);
        activeIdRef.current = sessionId;
        // The server picked the folder (the launch folder); the file tree needs it now.
        setProjectRoot(created.project_root || null);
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
    <div className="fixed inset-0 flex overflow-hidden bg-[#0b0f14] text-slate-100">
      <Sidebar
        sessions={sessions}
        activeId={activeId}
        userId={userId}
        devIdentity={Boolean(me?.dev_identity)}
        userName={me?.name || "Local"}
        profiles={llmProfiles}
        activeProfile={activeProfile}
        searchRef={searchRef}
        onNewChat={() => void onNewChat()}
        onSelect={(sessionId) => void loadSession(sessionId)}
        onDelete={(session) =>
          setConfirm({ kind: "delete-chat", sessionId: session.session_id, title: session.title })
        }
        onClearAll={() => setConfirm({ kind: "clear-all" })}
        onExport={activeId && messages.length ? onExport : undefined}
        onUserId={setUserId}
        onSwitchProfile={(name) => void onSwitchProfile(name)}
      />

      <main className="flex min-h-0 min-w-0 flex-1 flex-col overflow-hidden">
        <TopBar
          title={activeSession?.title || "New chat"}
          hasChat={Boolean(activeId)}
          projectRoot={projectRoot}
          defaultRoot={defaultRoot}
          sandboxLabel={sandboxLabel}
          filesOpen={filesOpen}
          onRename={(title) => void onRename(title)}
          onBrowse={() => void onBrowseProject()}
          onOpenPath={(path) => void openProject(path)}
          onToggleFiles={() => setFilesOpen((value) => !value)}
        />

        <div className="relative min-h-0 flex-1 space-y-4 overflow-y-auto px-6 py-6">
          <ChatTranscript
            messages={messages}
            sessionId={activeId}
            onRetry={busy ? undefined : () => void onRetry()}
          />
          {stream.runningId !== null && stream.runningId === activeId && (
            <LiveReply
              model={effectiveModel}
              thinking={stream.thinking}
              content={stream.content}
              tools={stream.tools}
              approvals={stream.approvals}
              onAnswer={onAnswerApproval}
              offline={stream.offline}
              onStop={() => void onStop()}
            />
          )}
          {!messages.length && !busy && (
            <div className="mx-auto mt-20 max-w-xl text-center text-slate-400">
              <p className="font-display text-3xl text-slate-200">What are we working on?</p>
              <p className="mt-3 text-sm leading-relaxed">
                {projectRoot || defaultRoot ? (
                  <>
                    Working in{" "}
                    <span className="font-mono text-slate-300">
                      {folderName(projectRoot || defaultRoot)}
                    </span>
                    . Change the folder from the chip at the top right.
                  </>
                ) : (
                  "No folder selected, so the agent uses a scratch folder. Pick one from the chip at the top right."
                )}
              </p>
              <div className="mt-6 flex flex-wrap justify-center gap-2">
                {[
                  "Explain how this project is organised",
                  "Find and fix any failing tests",
                  "Summarise what changed recently",
                ].map((idea) => (
                  <button
                    key={idea}
                    type="button"
                    className="btn-ghost text-xs"
                    onClick={() => setInput(idea)}
                  >
                    {idea}
                  </button>
                ))}
              </div>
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
          modelControl={
            <ModelChip
              catalog={catalog}
              loading={catalogLoading}
              model={effectiveModel}
              pinned={pinned}
              profiles={llmProfiles}
              activeProfile={activeProfile}
              recents={recentModels}
              disabled={busy}
              unavailablePin={unavailablePin}
              onSelectModel={(id) => void onSelectModel(id)}
              onUseProfileModel={() => void setChatModel(null)}
              onRefresh={() => void loadCatalog(true)}
            />
          }
          contextMeter={
            <ContextRing used={sessionStats?.context_tokens ?? 0} window={contextWindow} />
          }
          onInput={setInput}
          onPending={setPending}
          onError={setError}
          onSend={() => void onSend()}
          onStop={() => void onStop()}
        />
      </main>

      <ProjectPanel
        open={filesOpen}
        sessionId={activeId}
        userId={userId}
        projectRoot={projectRoot}
        treeVersion={treeVersion}
        selectedPath={previewPath}
        files={files}
        activity={toolActivity}
        onToggle={setFilesOpen}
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
