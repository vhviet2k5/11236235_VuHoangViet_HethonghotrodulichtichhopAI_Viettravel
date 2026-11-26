import { useCallback, useEffect, useRef, useState } from "react";
import { ArrowDown, History, Loader2, MessageSquarePlus, Pencil } from "lucide-react";
import {
  fetchChatTranscript,
  listChatSessions,
  renameChatSession,
  sendAnswer,
  streamChat,
} from "../../lib/api";
import type { AskUserEvent, ChatEvent, ChatSessionMeta } from "../../lib/types";
import { ChatInputBar } from "./ChatInput";
import { EventRenderer } from "./EventRenderer";
import { MessageBubble, QuestionBubble } from "./MessageBubble";
import { AskUserCard } from "./cards/AskUserCard";

type Item =
  | { kind: "event"; event: ChatEvent }
  | { kind: "user"; text: string }
  | { kind: "assistant"; text: string }
  | { kind: "divider"; label: string }
  | { kind: "note"; text: string };

interface ChatWindowProps {
  tripId?: string | null;
  /** Optional first message auto-sent when the window opens (create-plan flow). */
  seedMessage?: string | null;
}

/** localStorage key holding the active conversation id for a trip context. */
const sessionKey = (tripId: string | null) => `vt.chat.session.${tripId ?? "main"}`;
/** localStorage key holding the rendered conversation so cards and pending
 *  questions survive a page refresh (the server transcript is text-only). */
const logKey = (tripId: string | null) => `vt.chat.log.${tripId ?? "main"}`;
const MAX_LOG_ITEMS = 80;

type StoredItem =
  | { k: "event"; e: ChatEvent }
  | { k: "user"; t: string }
  | { k: "assistant"; t: string }
  | { k: "div"; l: string }
  | { k: "note"; t: string };

interface StoredLog {
  sessionId: string | null;
  pendingAsk: AskUserEvent | null;
  items: StoredItem[];
}

function toStored(item: Item): StoredItem {
  switch (item.kind) {
    case "event":
      return { k: "event", e: item.event };
    case "user":
      return { k: "user", t: item.text };
    case "assistant":
      return { k: "assistant", t: item.text };
    case "divider":
      return { k: "div", l: item.label };
    case "note":
      return { k: "note", t: item.text };
  }
}

function fromStored(s: StoredItem): Item {
  switch (s.k) {
    case "event":
      return { kind: "event", event: s.e };
    case "user":
      return { kind: "user", text: s.t };
    case "assistant":
      return { kind: "assistant", text: s.t };
    case "div":
      return { kind: "divider", label: s.l };
    case "note":
      return { kind: "note", text: s.t };
  }
}

const SUGGESTIONS = ["2 ngày ở Hạ Long cuối tuần sau", "Đi biển, bờ biển nào đẹp tháng này?"];

export function ChatWindow({ tripId = null, seedMessage = null }: ChatWindowProps) {
  const [items, setItems] = useState<Item[]>([]);
  const [sessionId, setSessionId] = useState<string | null>(null);
  const [sessions, setSessions] = useState<ChatSessionMeta[]>([]);
  const [historyOpen, setHistoryOpen] = useState(false);
  const [editingId, setEditingId] = useState<string | null>(null);
  const [draftTitle, setDraftTitle] = useState("");
  const [savingTitle, setSavingTitle] = useState(false);
  const [titleError, setTitleError] = useState<string | null>(null);
  const [streaming, setStreaming] = useState(false);
  const [pendingAsk, setPendingAsk] = useState<AskUserEvent | null>(null);
  const [answering, setAnswering] = useState(false);
  const [askError, setAskError] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [failedMessage, setFailedMessage] = useState<string | null>(null);
  const [pinned, setPinned] = useState(true);
  const [hydrated, setHydrated] = useState(false);
  const seededRef = useRef(false);
  const restoredRef = useRef(false);
  const sessionIdRef = useRef<string | null>(null);
  const itemsRef = useRef<Item[]>([]);
  const pendingAskRef = useRef<AskUserEvent | null>(null);
  const abortRef = useRef<AbortController | null>(null);
  const scrollRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    itemsRef.current = items;
  }, [items]);

  useEffect(() => {
    pendingAskRef.current = pendingAsk;
  }, [pendingAsk]);

  const rememberSession = useCallback(
    (id: string | null) => {
      sessionIdRef.current = id;
      setSessionId(id);
      if (id) localStorage.setItem(sessionKey(tripId), id);
      else localStorage.removeItem(sessionKey(tripId));
    },
    [tripId]
  );

  // Restore the conversation once on mount. The local event log wins over the
  // server transcript because it keeps cards and pending questions.
  useEffect(() => {
    if (restoredRef.current) return;
    restoredRef.current = true;
    if (seedMessage) {
      setHydrated(true);
      return;
    }
    let localLog: StoredLog | null = null;
    const raw = localStorage.getItem(logKey(tripId));
    if (raw) {
      try {
        localLog = JSON.parse(raw) as StoredLog;
      } catch {
        localLog = null;
      }
    }
    (async () => {
      if (localLog && localLog.items.length > 0) {
        setItems(localLog.items.map(fromStored));
        if (localLog.sessionId) {
          try {
            const transcript = await fetchChatTranscript(localLog.sessionId);
            if (transcript.trip_id === tripId || (tripId && transcript.trip_id === null)) {
              rememberSession(localLog.sessionId);
            } else {
              rememberSession(null);
            }
          } catch {
            // Older browser logs may point at an ID that was never persisted.
            // Keep the visible log, but start a fresh server conversation.
            rememberSession(null);
          }
        }
        if (localLog.pendingAsk) setPendingAsk(localLog.pendingAsk);
        setHydrated(true);
      } else {
        const saved = localStorage.getItem(sessionKey(tripId));
        if (saved) {
          try {
            const t = await fetchChatTranscript(saved);
            if (t.trip_id !== tripId && !(tripId && t.trip_id === null)) {
              throw new Error("Wrong trip context");
            }
            if (t.messages.length > 0) {
              setItems([
                { kind: "divider", label: "Cuộc trò chuyện trước" },
                ...t.messages.map((m) => ({ kind: m.role, text: m.text } as Item)),
              ]);
              rememberSession(t.session_id);
            }
          } catch {
            localStorage.removeItem(sessionKey(tripId));
          }
        }
        setHydrated(true);
      }
      // History list for the dropdown; not needed for hydration.
      try {
        setSessions(await listChatSessions(tripId));
      } catch {
        /* history list is optional */
      }
    })();
  }, [tripId, rememberSession, seedMessage]);

  // Persist the rendered conversation after hydration so a refresh restores it.
  useEffect(() => {
    if (!hydrated) return;
    const log: StoredLog = {
      sessionId,
      pendingAsk,
      items: items.slice(-MAX_LOG_ITEMS).map(toStored),
    };
    try {
      localStorage.setItem(logKey(tripId), JSON.stringify(log));
    } catch {
      /* storage full - the server transcript remains the fallback */
    }
  }, [hydrated, items, pendingAsk, sessionId, tripId]);

  // Keep the view glued to the bottom only while the user is already there;
  // scrolling up to reread is never fought by the next streamed event.
  useEffect(() => {
    const el = scrollRef.current;
    if (el && pinned) el.scrollTo({ top: el.scrollHeight, behavior: "smooth" });
  }, [items, streaming, pendingAsk, pinned]);

  const handleScroll = useCallback(() => {
    const el = scrollRef.current;
    if (!el) return;
    setPinned(el.scrollHeight - el.scrollTop - el.clientHeight < 140);
  }, []);

  const scrollToBottom = useCallback(() => {
    const el = scrollRef.current;
    if (!el) return;
    el.scrollTo({ top: el.scrollHeight, behavior: "smooth" });
    setPinned(true);
  }, []);

  // Close the history dropdown on Escape.
  useEffect(() => {
    if (!historyOpen) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") setHistoryOpen(false);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [historyOpen]);

  const startNewConversation = useCallback(() => {
    if (streaming) return;
    setItems([]);
    setPendingAsk(null);
    setAskError(null);
    setError(null);
    setFailedMessage(null);
    setHistoryOpen(false);
    rememberSession(null);
  }, [rememberSession, streaming]);

  const openSession = useCallback(
    async (id: string) => {
      if (streaming) return;
      setHistoryOpen(false);
      setPendingAsk(null);
      setAskError(null);
      setError(null);
      setFailedMessage(null);
      try {
        const t = await fetchChatTranscript(id);
        if (t.trip_id !== tripId) throw new Error("Wrong trip context");
        setItems([
          { kind: "divider", label: "Cuộc trò chuyện trước" },
          ...t.messages.map((m) => ({ kind: m.role, text: m.text } as Item)),
        ]);
        rememberSession(t.session_id);
      } catch {
        setError("Không thể tải cuộc trò chuyện này.");
      }
    },
    [rememberSession, streaming, tripId]
  );

  const saveTitle = useCallback(async (event: React.FormEvent) => {
    event.preventDefault();
    if (!editingId) return;
    const title = draftTitle.trim();
    if (!title) {
      setTitleError("Hãy nhập tên cuộc trò chuyện.");
      return;
    }
    setSavingTitle(true);
    setTitleError(null);
    try {
      await renameChatSession(editingId, title);
      setSessions((prev) => prev.map((s) => s.id === editingId ? { ...s, title } : s));
      setEditingId(null);
    } catch {
      setTitleError("Không đổi được tên. Hãy thử lại.");
    } finally {
      setSavingTitle(false);
    }
  }, [editingId, draftTitle]);

  const runStream = useCallback(
    async (message: string) => {
      const controller = new AbortController();
      abortRef.current = controller;
      const startLen = itemsRef.current.length;
      setItems((prev) => [...prev, { kind: "user", text: message }]);
      setStreaming(true);
      setError(null);
      setFailedMessage(null);
      setPinned(true);
      await streamChat(message, sessionIdRef.current, tripId, {
        onSessionId: (id) => {
          rememberSession(id);
          setSessions((prev) =>
            prev.some((s) => s.id === id)
              ? prev
              : [{ id, trip_id: tripId, updated_at: Date.now() / 1000, title: message }, ...prev]
          );
        },
        onEvent: (event) => {
          setItems((prev) => [...prev, { kind: "event", event }]);
          if (event.type === "ask_user") setPendingAsk(event);
        },
        onDone: () => {
          setStreaming(false);
          abortRef.current = null;
        },
        onError: (msg) => {
          setStreaming(false);
          abortRef.current = null;
          // A question already on screen stays usable; otherwise roll the
          // failed turn back so "Gửi lại" re-sends it cleanly.
          if (pendingAskRef.current) {
            setError(msg);
            return;
          }
          setItems(itemsRef.current.slice(0, startLen));
          setFailedMessage(message);
          setError(msg);
        },
      }, controller.signal);
    },
    [tripId, rememberSession]
  );

  const handleSend = useCallback(
    (text: string) => {
      if (streaming && !pendingAsk) return;
      void runStream(text);
    },
    [runStream, streaming, pendingAsk]
  );

  const handleStop = useCallback(() => {
    abortRef.current?.abort();
    setStreaming(false);
    setItems((prev) => [...prev, { kind: "note", text: "Bạn đã dừng trợ lý." }]);
  }, []);

  const handleRetry = useCallback(() => {
    if (!failedMessage) return;
    const message = failedMessage;
    setFailedMessage(null);
    setError(null);
    void runStream(message);
  }, [failedMessage, runStream]);

  /** The user's answer is echoed with the label they tapped, never the raw
   *  option value; a failed POST keeps the question open for another try. */
  const handleAskAnswer = useCallback(
    async (questionId: string, value: string, label: string) => {
      const sid = sessionIdRef.current;
      if (!sid || answering) return;
      setAnswering(true);
      setAskError(null);
      try {
        const ok = await sendAnswer(sid, questionId, value);
        if (ok) {
          setItems((prev) => [...prev, { kind: "user", text: label }]);
          setPendingAsk(null);
        } else {
          setAskError("Không gửi được câu trả lời. Câu hỏi vẫn đang mở, hãy thử lại.");
        }
      } catch {
        setAskError("Không gửi được câu trả lời. Câu hỏi vẫn đang mở, hãy thử lại.");
      } finally {
        setAnswering(false);
      }
    },
    [answering]
  );

  useEffect(() => {
    if (!seededRef.current && seedMessage) {
      seededRef.current = true;
      void runStream(seedMessage);
    }
  }, [seedMessage, runStream]);

  const activeTitle = sessions.find((s) => s.id === sessionId)?.title;

  return (
    <div className="flex h-full flex-col">
      <div className="flex items-center justify-between border-b border-blue-100 bg-white px-3 py-1.5 text-xs">
        <span className="min-w-0 flex-1 truncate text-gray-400">
          {activeTitle ? `Cuộc trò chuyện: ${activeTitle}` : ""}
        </span>
        <div className="relative flex shrink-0 items-center gap-1">
            <>
              <button
                onClick={() => {
                  setHistoryOpen((o) => !o);
                  if (!historyOpen) void listChatSessions(tripId).then(setSessions).catch(() => {});
                }}
                disabled={streaming}
                aria-expanded={historyOpen}
                aria-haspopup="menu"
                className="flex items-center gap-1 rounded-full px-2.5 py-1 text-gray-500
                  transition-colors hover:bg-blue-50 hover:text-primary"
              >
                <History className="size-3.5" /> Lịch sử
              </button>
              {historyOpen && (
                <>
                  <div className="fixed inset-0 z-10" aria-hidden onClick={() => setHistoryOpen(false)} />
                  <div
                    role="menu"
                    className="absolute right-0 top-8 z-20 max-h-72 w-72 overflow-y-auto rounded-xl
                      border border-blue-100 bg-white py-1 shadow-lg"
                  >
                    {sessions.length === 0 && <p className="px-3 py-2 text-gray-500">Chưa có cuộc trò chuyện nào.</p>}
                    {sessions.map((s) => (
                      <div key={s.id} className={"flex items-center hover:bg-blue-50 " + (s.id === sessionId ? "bg-blue-50/70" : "")}>
                        <button
                          role="menuitem"
                          onClick={() => void openSession(s.id)}
                          className="min-w-0 flex-1 px-3 py-2 text-left"
                        >
                          <span className="block truncate text-gray-800">{s.title || "(Không có tiêu đề)"}</span>
                          <span className="block text-[10px] text-gray-400">
                            {new Date(s.updated_at * 1000).toLocaleString("vi-VN")}
                          </span>
                        </button>
                        <button
                          type="button"
                          aria-label={`Đổi tên ${s.title || "cuộc trò chuyện"}`}
                          onClick={() => { setEditingId(s.id); setDraftTitle(s.title); setTitleError(null); }}
                          className="mr-2 rounded-full p-2 text-gray-500 hover:bg-blue-100 hover:text-primary"
                        ><Pencil className="size-3.5" /></button>
                      </div>
                    ))}
                    {editingId && (
                      <form onSubmit={(event) => void saveTitle(event)} className="border-t border-blue-100 px-3 py-2">
                        <label htmlFor="chat-title" className="mb-1 block text-gray-600">Tên cuộc trò chuyện</label>
                        <input id="chat-title" autoFocus maxLength={80} value={draftTitle} onChange={(event) => setDraftTitle(event.target.value)} className="w-full rounded-lg border border-blue-200 px-2 py-1.5 outline-none focus:border-primary" />
                        {titleError && <p role="alert" className="mt-1 text-red-600">{titleError}</p>}
                        <div className="mt-2 flex justify-end gap-2">
                          <button type="button" onClick={() => setEditingId(null)} className="px-2 py-1 text-gray-500">Hủy</button>
                          <button type="submit" disabled={savingTitle} className="rounded-lg bg-primary px-3 py-1 font-medium text-white disabled:opacity-50">Lưu tên</button>
                        </div>
                      </form>
                    )}
                  </div>
                </>
              )}
            </>
          {(sessionId || items.length > 0) && (
            <button
              onClick={startNewConversation}
              disabled={streaming}
              className="flex items-center gap-1 rounded-full px-2.5 py-1 text-gray-500
                transition-colors hover:bg-blue-50 hover:text-primary"
            >
              <MessageSquarePlus className="size-3.5" /> Mới
            </button>
          )}
        </div>
      </div>
      <div className="relative min-h-0 flex-1">
        <div ref={scrollRef} onScroll={handleScroll} className="h-full space-y-3 overflow-y-auto px-3 py-4">
          {items.length === 0 && !streaming && (
            <div className="mt-10 text-center">
              <p className="text-sm font-medium text-gray-500">Bạn muốn đi đâu ở Việt Nam?</p>
              <div className="mx-auto mt-3 max-w-xs space-y-1.5">
                {SUGGESTIONS.map((s) => (
                  <button
                    key={s}
                    onClick={() => handleSend(s)}
                    className="block w-full rounded-full border border-blue-200 bg-blue-50/50 px-3
                      py-2 text-xs text-gray-600 transition-colors hover:border-primary hover:text-primary"
                  >
                    {s}
                  </button>
                ))}
              </div>
            </div>
          )}
          {items.map((item, i) => {
            if (item.kind === "user") return <MessageBubble key={i} role="user" text={item.text} />;
            if (item.kind === "assistant") return <MessageBubble key={i} role="assistant" text={item.text} />;
            if (item.kind === "note")
              return (
                <p key={i} className="text-center text-[11px] italic text-gray-400">
                  {item.text}
                </p>
              );
            if (item.kind === "divider")
              return (
                <div key={i} className="flex items-center gap-2 py-1">
                  <span className="h-px flex-1 bg-blue-100" />
                  <span className="text-[10px] uppercase tracking-wide text-gray-400">{item.label}</span>
                  <span className="h-px flex-1 bg-blue-100" />
                </div>
              );
            // The question is part of the agent's response here; answering
            // happens in the answer panel below the chat.
            if (item.event.type === "ask_user")
              return <QuestionBubble key={i} question={item.event.question} />;
            if (item.event.type === "agent_message")
              return <MessageBubble key={i} role="assistant" text={item.event.text} />;
            return (
              <div key={i} className="flex justify-start pl-9">
                <EventRenderer event={item.event} />
              </div>
            );
          })}
          {streaming && !pendingAsk && (
            <div role="status" className="flex items-center gap-2 pl-9 text-xs text-gray-400">
              <Loader2 className="size-3.5 animate-spin" /> Trợ lý đang xử lý…
            </div>
          )}
          {error && (
            <div
              role="alert"
              className="flex items-center justify-between gap-2 rounded-xl bg-red-50 px-3 py-2 text-xs text-red-700"
            >
              <span className="min-w-0 flex-1">{error}</span>
              {failedMessage && (
                <button
                  onClick={handleRetry}
                  className="shrink-0 rounded-full bg-red-600 px-3 py-1 font-medium text-white transition-colors hover:bg-red-700"
                >
                  Gửi lại
                </button>
              )}
            </div>
          )}
        </div>
        {!pinned && (
          <button
            onClick={scrollToBottom}
            aria-label="Xuống cuối cuộc trò chuyện"
            className="absolute bottom-3 left-1/2 z-10 flex -translate-x-1/2 items-center gap-1
              rounded-full border border-blue-100 bg-white px-3 py-1.5 text-xs font-medium text-primary
              shadow-md transition-colors hover:bg-blue-50"
          >
            <ArrowDown className="size-3.5" /> Về cuối
          </button>
        )}
      </div>
      {pendingAsk ? (
        <div className="border-t border-blue-100 bg-white px-3 py-3">
          <AskUserCard event={pendingAsk} onAnswer={handleAskAnswer} disabled={answering} error={askError} />
        </div>
      ) : (
        <ChatInputBar onSend={handleSend} disabled={streaming} streaming={streaming} onStop={handleStop} />
      )}
    </div>
  );
}
