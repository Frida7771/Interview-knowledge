import { useEffect, useRef, useState } from "react";
import axios from "axios";
import { API_BASE } from "./config";

type ContextItem = {
  chunk: string;
  source?: string | null;
  score?: number | null;
  doc_title?: string | null;
  chunk_idx?: number | null;
  total_chunks?: number | null;
};

type ChatMessage = {
  id: string;
  role: "user" | "assistant";
  content: string;
  context?: string[];
  contextItems?: ContextItem[];
};

type ChatSummary = {
  uuid: string;
  title: string;
  update_at?: number;
  exclude_kb_qa?: boolean;
};

const CHAT_STORAGE_KEY = "kb-last-chat";
const EXCLUDE_QA_STORAGE_KEY = "kb-default-exclude-qa";

const sourceLabel = (source?: string | null): string => {
  if (source === "qa") return "Prior chat Q&A";
  if (source === "upload") return "Uploaded document";
  return "Knowledge base";
};

const sourceTone = (source?: string | null): string => {
  if (source === "qa") return "#7c3aed";
  if (source === "upload") return "#2563eb";
  return "#475569";
};

type ChatPageProps = {
  token: string;
  onLogout?: () => void;
  initialKbUuid?: string | null;
  onKbChange?: (uuid: string) => void;
};

const extractErrorMessage = (err: any): string => {
  const detail =
    err?.detail ||
    err?.response?.data?.detail ||
    err?.response?.data ||
    null;
  if (detail?.msg) return String(detail.msg);
  if (detail?.message) return String(detail.message);
  return String(err?.message || "Request failed, please verify backend service or token");
};

const isChatMissingError = (err: any): boolean => {
  const detail =
    err?.detail ||
    err?.response?.data?.detail ||
    err?.response?.data ||
    null;
  const code = detail?.code ?? err?.status ?? err?.response?.status;
  const message = (
    detail?.msg ||
    detail?.message ||
    err?.message ||
    ""
  ).toString().toLowerCase();
  if (code === 404) return true;
  return message.includes("chat not found");
};

const ChatPage = ({
  token,
  onLogout,
  initialKbUuid,
  onKbChange,
}: ChatPageProps) => {
  const [kbUuid, setKbUuid] = useState(initialKbUuid || "");
  const [chatUuid, setChatUuid] = useState<string | null>(() => {
    if (typeof window === "undefined") {
      return null;
    }
    return window.localStorage.getItem(CHAT_STORAGE_KEY) || null;
  });
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [input, setInput] = useState("");
  const [loading, setLoading] = useState(false);
  const [historyLoading, setHistoryLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [chats, setChats] = useState<ChatSummary[]>([]);
  const [chatsLoading, setChatsLoading] = useState(false);
  const [chatListError, setChatListError] = useState<string | null>(null);
  const [defaultExcludeQa, setDefaultExcludeQa] = useState<boolean>(() => {
    if (typeof window === "undefined") return false;
    return window.localStorage.getItem(EXCLUDE_QA_STORAGE_KEY) === "1";
  });
  const currentChat = chats.find((c) => c.uuid === chatUuid);
  const currentExcludeQa = currentChat?.exclude_kb_qa ?? defaultExcludeQa;
  const chatBoxRef = useRef<HTMLDivElement | null>(null);
  const userScrollingRef = useRef(false);

  const hasToken = token.trim().length > 0;

  useEffect(() => {
    setKbUuid(initialKbUuid || "");
  }, [initialKbUuid]);

  const persistChatUuid = (uuid: string | null) => {
    setChatUuid(uuid);
    if (typeof window !== "undefined") {
      if (uuid) {
        window.localStorage.setItem(CHAT_STORAGE_KEY, uuid);
      } else {
        window.localStorage.removeItem(CHAT_STORAGE_KEY);
      }
    }
  };

  const handleKbChange = (value: string) => {
    setKbUuid(value);
    onKbChange?.(value);
  };

  const loadChats = async () => {
    if (!hasToken) return;
    setChatsLoading(true);
    setChatListError(null);
    try {
      const authHeader = { Authorization: `Bearer ${token.trim()}` };
      const res = await axios.get(`${API_BASE}/api/v1/chat/list`, {
        headers: authHeader,
        params: { page: 1, size: 50 },
      });
      const list = res.data?.data?.list ?? [];
      setChats(list);
    } catch (e: any) {
      const msg =
        e?.response?.data?.detail?.msg ||
        e?.response?.data?.msg ||
        e?.message ||
        "Failed to load chat list";
      setChatListError(String(msg));
    } finally {
      setChatsLoading(false);
    }
  };

  useEffect(() => {
    loadChats();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [token]);

  const handleRenameChat = async (uuid: string, currentTitle: string) => {
    if (!hasToken) return;
    const draft = window.prompt("Rename chat", currentTitle || "");
    if (draft === null) {
      return;
    }
    const trimmed = draft.trim();
    if (!trimmed) {
      alert("Title cannot be empty");
      return;
    }
    try {
      const authHeader = { Authorization: `Bearer ${token.trim()}` };
      await axios.put(
        `${API_BASE}/api/v1/chat/${uuid}`,
        { title: trimmed },
        { headers: authHeader }
      );
      setChats((prev) =>
        prev.map((chat) =>
          chat.uuid === uuid ? { ...chat, title: trimmed } : chat
        )
      );
    } catch (e: any) {
      const msg =
        e?.response?.data?.detail?.msg ||
        e?.response?.data?.msg ||
        e?.message ||
        "Failed to rename chat";
      setChatListError(String(msg));
    }
  };


  useEffect(() => {
    if (!chatUuid || !hasToken) {
      if (!chatUuid && !loading) {
        setMessages([]);
      }
      return;
    }
    if (loading) {
      return;
    }
    let cancelled = false;
    const loadHistory = async () => {
      setHistoryLoading(true);
      try {
        const authHeader = { Authorization: `Bearer ${token.trim()}` };
        const res = await axios.get(
          `${API_BASE}/api/v1/chat/${chatUuid}/messages`,
          { headers: authHeader }
        );
        if (cancelled) {
          return;
        }
        const list = Array.isArray(res.data) ? res.data : [];
        setMessages(
          list.map((m: any) => ({
            id: m.uuid as string,
            role: m.role === "assistant" ? "assistant" : "user",
            content: m.content as string,
          }))
        );
      } catch (e) {
        if (!cancelled) {
          setMessages([]);
          persistChatUuid(null);
        }
      } finally {
        if (!cancelled) {
          setHistoryLoading(false);
        }
      }
    };
    loadHistory();
    return () => {
      cancelled = true;
    };
  }, [chatUuid, hasToken, token]);

  useEffect(() => {
    userScrollingRef.current = false;
  }, [chatUuid]);

  useEffect(() => {
    if (historyLoading) {
      return;
    }
    if (userScrollingRef.current) {
      return;
    }
    if (!chatBoxRef.current) {
      return;
    }
    chatBoxRef.current.scrollTop = chatBoxRef.current.scrollHeight;
  }, [messages, historyLoading]);

  const handleChatScroll = () => {
    const node = chatBoxRef.current;
    if (!node) return;
    const nearBottom =
      node.scrollHeight - (node.scrollTop + node.clientHeight) < 40;
    userScrollingRef.current = !nearBottom;
  };

  const ensureChatExists = async (forceNew = false): Promise<string> => {
    if (chatUuid && !forceNew) {
      return chatUuid;
    }
    const authHeader = { Authorization: `Bearer ${token.trim()}` };
    const res = await axios.post(
      `${API_BASE}/api/v1/chat`,
      {
        kb_uuid: kbUuid.trim() || null,
        title: null,
        exclude_kb_qa: defaultExcludeQa,
      },
      { headers: authHeader }
    );
    const created = res.data?.data;
    const createdUuid: string | null =
      (created?.uuid as string | undefined) ?? null;
    if (!createdUuid) {
      throw new Error("Failed to create chat: missing uuid");
    }
    persistChatUuid(createdUuid);
    const normalizedChat: ChatSummary = {
      uuid: createdUuid,
      title: created?.title || "Untitled chat",
      update_at: created?.update_at ?? Date.now(),
      exclude_kb_qa: !!created?.exclude_kb_qa,
    };
    setChats((prev) => [
      normalizedChat,
      ...prev.filter((c) => c.uuid !== createdUuid),
    ]);
    return createdUuid;
  };

  const handleToggleDefaultExcludeQa = (value: boolean) => {
    setDefaultExcludeQa(value);
    if (typeof window !== "undefined") {
      if (value) {
        window.localStorage.setItem(EXCLUDE_QA_STORAGE_KEY, "1");
      } else {
        window.localStorage.removeItem(EXCLUDE_QA_STORAGE_KEY);
      }
    }
  };

  const handleToggleCurrentExcludeQa = async (value: boolean) => {
    if (!chatUuid || !hasToken) {
      handleToggleDefaultExcludeQa(value);
      return;
    }
    const authHeader = { Authorization: `Bearer ${token.trim()}` };
    try {
      await axios.put(
        `${API_BASE}/api/v1/chat/${chatUuid}`,
        { exclude_kb_qa: value },
        { headers: authHeader }
      );
      setChats((prev) =>
        prev.map((chat) =>
          chat.uuid === chatUuid ? { ...chat, exclude_kb_qa: value } : chat
        )
      );
    } catch (e: any) {
      const msg =
        e?.response?.data?.detail?.msg ||
        e?.response?.data?.msg ||
        e?.message ||
        "Failed to update chat settings";
      setError(String(msg));
    }
  };

  const streamAssistantReply = async (
    currentChatUuid: string,
    question: string
  ) => {
    const response = await fetch(
      `${API_BASE}/api/v1/chat/${currentChatUuid}/message/stream`,
      {
        method: "POST",
        headers: {
          Authorization: `Bearer ${token.trim()}`,
          "Content-Type": "application/json",
        },
        body: JSON.stringify({ content: question }),
      }
    );
    if (!response.ok) {
      const text = await response.text();
      let parsed: any = null;
      try {
        parsed = text ? JSON.parse(text) : null;
      } catch (_) {
        parsed = null;
      }
      const error: any = new Error(
        parsed?.detail?.msg ||
          parsed?.detail?.message ||
          text ||
          "Stream request failed"
      );
      error.status = response.status;
      error.detail = parsed?.detail || parsed;
      throw error;
    }

    const assistantId = `${Date.now()}-assistant`;
    setMessages((prev) => [
      ...prev,
      { id: assistantId, role: "assistant", content: "" },
    ]);

    const reader = response.body?.getReader();
    const decoder = new TextDecoder();

    const applyEvent = (event: any) => {
      if (!event || typeof event !== "object") return;
      if (event.type === "text" && typeof event.content === "string") {
        setMessages((prev) =>
          prev.map((msg) =>
            msg.id === assistantId
              ? { ...msg, content: msg.content + event.content }
              : msg
          )
        );
      } else if (event.type === "meta" && Array.isArray(event.context_items)) {
        const items: ContextItem[] = event.context_items.map((it: any) => ({
          chunk: typeof it?.chunk === "string" ? it.chunk : "",
          source: it?.source ?? null,
          score: typeof it?.score === "number" ? it.score : null,
          doc_title: typeof it?.doc_title === "string" ? it.doc_title : null,
          chunk_idx: typeof it?.chunk_idx === "number" ? it.chunk_idx : null,
          total_chunks:
            typeof it?.total_chunks === "number" ? it.total_chunks : null,
        }));
        setMessages((prev) =>
          prev.map((msg) =>
            msg.id === assistantId ? { ...msg, contextItems: items } : msg
          )
        );
      }
    };

    const parseEventBlock = (block: string) => {
      // SSE frame: one or more lines, each prefixed with a field name.
      // We only care about `data:` lines; multiple data lines in the same
      // event must be re-joined with "\n" per the spec.
      const dataLines: string[] = [];
      for (const rawLine of block.split("\n")) {
        if (!rawLine || rawLine.startsWith(":")) continue; // skip comments
        if (!rawLine.startsWith("data:")) continue;
        // strip "data:" plus optional single leading space
        let value = rawLine.slice(5);
        if (value.startsWith(" ")) value = value.slice(1);
        dataLines.push(value);
      }
      if (dataLines.length === 0) return;
      const payload = dataLines.join("\n");
      try {
        applyEvent(JSON.parse(payload));
      } catch (_) {
        // tolerate malformed payload
      }
    };

    const consumeBuffer = (buffer: string, flush: boolean): string => {
      let working = buffer;
      // SSE delimiter is a blank line. Tolerate \r\n\r\n too.
      const splitOn = (b: string): { event?: string; rest: string } => {
        const idxN = b.indexOf("\n\n");
        const idxR = b.indexOf("\r\n\r\n");
        let cut = -1;
        let sepLen = 0;
        if (idxN >= 0 && (idxR < 0 || idxN < idxR)) {
          cut = idxN;
          sepLen = 2;
        } else if (idxR >= 0) {
          cut = idxR;
          sepLen = 4;
        }
        if (cut < 0) return { rest: b };
        return { event: b.slice(0, cut), rest: b.slice(cut + sepLen) };
      };

      while (true) {
        const { event, rest } = splitOn(working);
        if (event === undefined) break;
        working = rest;
        const block = event.trim();
        if (block) parseEventBlock(block);
      }
      if (flush) {
        const tail = working.trim();
        if (tail) parseEventBlock(tail);
        return "";
      }
      return working;
    };

    try {
      if (!reader) {
        const text = await response.text();
        consumeBuffer(text, true);
        return;
      }

      let buffer = "";
      while (true) {
        const { value, done } = await reader.read();
        if (done) break;
        buffer += decoder.decode(value, { stream: true });
        buffer = consumeBuffer(buffer, false);
      }
      buffer += decoder.decode();
      consumeBuffer(buffer, true);
    } catch (err) {
      setMessages((prev) => prev.filter((msg) => msg.id !== assistantId));
      throw err;
    }
  };

  const handleSend = async () => {
    const question = input.trim();
    if (!question || !hasToken || loading) return;

    setError(null);
    setInput("");
    const userMessageId = `${Date.now()}-user`;
    setMessages((prev) => [
      ...prev,
      { id: userMessageId, role: "user", content: question },
    ]);

    const wasNewChat = !chatUuid;

    try {
      setLoading(true);
      const currentChatUuid = await ensureChatExists();
      await streamAssistantReply(currentChatUuid, question);
      if (wasNewChat) {
        await loadChats();
      }
    } catch (e: any) {
      console.error(e);
      if (isChatMissingError(e)) {
        try {
          persistChatUuid(null);
          const freshChatUuid = await ensureChatExists(true);
          await streamAssistantReply(freshChatUuid, question);
          await loadChats();
          return;
        } catch (retryErr: any) {
          console.error(retryErr);
          setError(extractErrorMessage(retryErr));
          return;
        }
      }
      setError(extractErrorMessage(e));
    } finally {
      setLoading(false);
    }
  };

  return (
    <div style={styles.page}>
      <div style={styles.layout}>
        <div style={styles.sidebar}>
          <h3 style={styles.sidebarTitle}>Conversation Settings</h3>
          <label style={styles.label}>KB UUID (optional)</label>
          <input
            style={styles.input}
            placeholder="Knowledge base UUID (optional)"
            value={kbUuid}
            onChange={(e) => handleKbChange(e.target.value)}
          />
          <label style={styles.toggleRow}>
            <input
              type="checkbox"
              checked={!!currentExcludeQa}
              onChange={(e) =>
                chatUuid
                  ? handleToggleCurrentExcludeQa(e.target.checked)
                  : handleToggleDefaultExcludeQa(e.target.checked)
              }
            />
            <span>
              Exclude prior chat Q&amp;A from RAG
              {!chatUuid && (
                <span style={styles.toggleHint}> (default for new chats)</span>
              )}
            </span>
          </label>
          <div style={styles.buttonColumn}>
            <button
              style={styles.newChatBtn}
              onClick={() => {
                setMessages([]);
                persistChatUuid(null);
              }}
            >
              New chat
            </button>
            {onLogout && (
              <button style={styles.logoutBtn} onClick={onLogout}>
                Sign out
              </button>
            )}
          </div>
          <div style={styles.chatListHeader}>
            <div>Existing chats</div>
            <button
              style={styles.refreshBtn}
              onClick={() => loadChats()}
            >
              Refresh
            </button>
          </div>
          <div style={styles.chatList}>
            {chatsLoading ? (
              <div style={styles.placeholder}>Loading chats...</div>
            ) : chatListError ? (
              <div style={styles.error}>{chatListError}</div>
            ) : chats.length === 0 ? (
              <div style={styles.placeholder}>No chats yet.</div>
            ) : (
              chats.map((chat) => (
                <div key={chat.uuid} style={styles.chatListRow}>
                  <button
                    style={{
                      ...styles.chatListItem,
                      border:
                        chat.uuid === chatUuid
                          ? "1px solid #2563eb"
                          : "1px solid #e2e8f0",
                      background:
                        chat.uuid === chatUuid
                          ? "#dbeafe"
                          : "rgba(255,255,255,0.6)",
                    }}
                    onClick={() => persistChatUuid(chat.uuid)}
                  >
                    <div style={styles.chatListTitle}>
                      {chat.title || "Untitled chat"}
                    </div>
                    <div style={styles.chatListMeta}>
                      {chat.update_at
                        ? new Date(chat.update_at).toLocaleString()
                        : ""}
                    </div>
                  </button>
                  <div style={styles.chatRowActions}>
                    <button
                      style={styles.renameBtn}
                      onClick={() => handleRenameChat(chat.uuid, chat.title)}
                    >
                      Rename
                    </button>
                  </div>
                </div>
              ))
            )}
          </div>
          <div style={styles.hintBox}>
            <strong>Tip</strong>
            <p>When a knowledge base is bound, answers cite matching snippets.</p>
          </div>
        </div>

        <div style={styles.chatPanel}>
          <div style={styles.chatHeader}>
            <div>
              <div style={{ fontSize: 18, fontWeight: 600 }}>Intelligent chat</div>
              <div style={{ fontSize: 13, color: "#64748b" }}>
                Every turn is saved and synced into the selected knowledge base.
              </div>
            </div>
          </div>

          <div
            ref={chatBoxRef}
            style={styles.chatBox}
            onScroll={handleChatScroll}
          >
            {historyLoading ? (
              <div style={styles.placeholder}>Loading conversation...</div>
            ) : messages.length === 0 ? (
              <div style={styles.placeholder}>
                Start chatting and the knowledge will be written into the backend KB.
              </div>
            ) : (
              messages.map((m) => (
                <div
                  key={m.id}
                  style={{
                    display: "flex",
                    justifyContent:
                      m.role === "user" ? "flex-end" : "flex-start",
                    marginBottom: 12,
                  }}
                >
                  <div
                    style={{
                      ...styles.bubble,
                      backgroundColor:
                        m.role === "user" ? "#2563eb" : "#f8fafc",
                      color: m.role === "user" ? "#fff" : "#0f172a",
                      boxShadow:
                        m.role === "user"
                          ? "0 12px 30px rgba(37,99,235,0.35)"
                          : "0 10px 24px rgba(15,23,42,0.12)",
                    }}
                  >
                    {m.content}
                    {m.contextItems && m.contextItems.length > 0 ? (
                      <div style={styles.contextBox}>
                        <div style={styles.contextTitle}>Referenced snippets</div>
                        {m.contextItems.map((item, idx) => (
                          <div
                            key={`${m.id}-ctx-${idx}`}
                            style={{
                              ...styles.contextChunk,
                              borderLeftColor: sourceTone(item.source),
                            }}
                          >
                            <div style={styles.contextChunkMeta}>
                              <span
                                style={{
                                  ...styles.contextSourcePill,
                                  background: `${sourceTone(item.source)}20`,
                                  color: sourceTone(item.source),
                                }}
                              >
                                {sourceLabel(item.source)}
                              </span>
                              {item.doc_title && (
                                <span style={styles.contextScore}>
                                  {item.doc_title}
                                  {typeof item.chunk_idx === "number" &&
                                  typeof item.total_chunks === "number" &&
                                  item.total_chunks > 0
                                    ? ` · ${item.chunk_idx + 1}/${item.total_chunks}`
                                    : ""}
                                </span>
                              )}
                              {typeof item.score === "number" && (
                                <span style={styles.contextScore}>
                                  score {item.score.toFixed(2)}
                                </span>
                              )}
                            </div>
                            <div>{item.chunk}</div>
                          </div>
                        ))}
                      </div>
                    ) : (
                      m.context &&
                      m.context.length > 0 && (
                        <div style={styles.contextBox}>
                          <div style={styles.contextTitle}>Referenced snippets</div>
                          {m.context.map((chunk, idx) => (
                            <div
                              key={`${m.id}-ctx-${idx}`}
                              style={styles.contextChunk}
                            >
                              {chunk}
                            </div>
                          ))}
                        </div>
                      )
                    )}
                  </div>
                </div>
              ))
            )}
          </div>

          {error && <div style={styles.error}>{error}</div>}
          <div style={styles.inputRow}>
            <textarea
              style={styles.textarea}
              placeholder="Ask something..."
              value={input}
              onChange={(e) => setInput(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter" && !e.shiftKey) {
                  e.preventDefault();
                  handleSend();
                }
              }}
              rows={2}
              disabled={!hasToken || loading}
            />
            <button
              style={styles.sendBtn}
              onClick={handleSend}
              disabled={!hasToken || loading || !input.trim()}
            >
              {loading ? "Sending…" : "Send"}
            </button>
          </div>
        </div>
      </div>
    </div>
  );
};

const styles: Record<string, React.CSSProperties> = {
  page: {
    width: "100%",
    height: "100%",
    display: "flex",
    justifyContent: "center",
    alignItems: "center",
  },
  layout: {
    width: "100%",
    maxWidth: 1280,
    height: "640px",
    display: "grid",
    gridTemplateColumns: "320px 1fr",
    gap: 24,
    margin: "0 auto",
  },
  sidebar: {
    background: "rgba(255,255,255,0.95)",
    borderRadius: 20,
    padding: 24,
    boxShadow: "0 25px 50px rgba(15,23,42,0.15)",
    display: "flex",
    flexDirection: "column",
    gap: 16,
    height: "100%",
    minHeight: 0,
  },
  sidebarTitle: {
    margin: 0,
    fontSize: 18,
    fontWeight: 600,
  },
  label: {
    fontSize: 12,
    color: "#64748b",
    marginBottom: 4,
  },
  input: {
    padding: "10px 12px",
    borderRadius: 12,
    border: "1px solid #d0d7de",
    fontSize: 14,
  },
  chatPanel: {
    background: "rgba(255,255,255,0.97)",
    borderRadius: 24,
    boxShadow: "0 30px 65px rgba(15,23,42,0.18)",
    display: "flex",
    flexDirection: "column",
    padding: 24,
    height: "100%",
    minHeight: 0,
  },
  chatHeader: {
    paddingBottom: 12,
    borderBottom: "1px solid rgba(148,163,184,0.3)",
    marginBottom: 16,
  },
  chatBox: {
    flex: 1,
    borderRadius: 16,
    border: "1px solid #e2e8f0",
    padding: 16,
    marginBottom: 16,
    overflowY: "auto",
    background: "#f8fafc",
    minHeight: 0,
  },
  placeholder: {
    textAlign: "center",
    color: "#94a3b8",
    marginTop: 40,
    fontSize: 14,
  },
  bubble: {
    maxWidth: "70%",
    padding: "12px 16px",
    borderRadius: 18,
    fontSize: 15,
    lineHeight: 1.6,
    wordBreak: "break-word",
    // preserve newlines emitted by the model (lists, paragraphs, code blocks)
    whiteSpace: "pre-wrap",
  },
  inputRow: {
    display: "flex",
    gap: 8,
    marginTop: 4,
  },
  textarea: {
    flex: 1,
    padding: "10px 12px",
    borderRadius: 12,
    border: "1px solid #d0d7de",
    fontSize: 14,
    resize: "none",
    fontFamily: "inherit",
  },
  sendBtn: {
    padding: "0 18px",
    borderRadius: 12,
    border: "none",
    background: "#2563eb",
    color: "#fff",
    fontSize: 14,
    cursor: "pointer",
    minWidth: 100,
    boxShadow: "0 15px 30px rgba(37,99,235,0.4)",
  },
  error: {
    color: "#dc2626",
    fontSize: 12,
    marginBottom: 4,
  },
  loginBtn: {
    padding: "0 16px",
    borderRadius: 8,
    border: "none",
    background: "#1677ff",
    color: "#fff",
    fontSize: 14,
    cursor: "pointer",
    minWidth: 80,
    alignSelf: "flex-end",
  },
  logoutBtn: {
    padding: "10px 14px",
    borderRadius: 12,
    border: "1px solid #e2e8f0",
    background: "#fff",
    color: "#0f172a",
    fontSize: 14,
    cursor: "pointer",
    marginTop: 8,
  },
  buttonColumn: {
    display: "flex",
    flexDirection: "column",
    gap: 8,
    marginTop: 8,
  },
  newChatBtn: {
    padding: "10px 14px",
    borderRadius: 12,
    border: "1px solid #d0d7de",
    background: "#f1f5f9",
    color: "#0f172a",
    fontSize: 14,
    cursor: "pointer",
  },
  chatListHeader: {
    display: "flex",
    justifyContent: "space-between",
    alignItems: "center",
    marginTop: 16,
    marginBottom: 8,
    fontSize: 14,
    color: "#0f172a",
  },
  refreshBtn: {
    border: "none",
    background: "transparent",
    color: "#2563eb",
    cursor: "pointer",
    fontSize: 13,
  },
  chatList: {
    flex: 1,
    overflowY: "auto",
    display: "flex",
    flexDirection: "column",
    gap: 10,
    minHeight: 0,
  },
  chatListRow: {
    display: "flex",
    gap: 8,
    alignItems: "center",
  },
  chatListItem: {
    padding: "12px 16px",
    borderRadius: 12,
    display: "flex",
    flexDirection: "column",
    textAlign: "left",
    cursor: "pointer",
    background: "#fff",
    flex: 1,
    maxWidth: 220,
  },
  chatListTitle: {
    fontSize: 14,
    fontWeight: 600,
    color: "#0f172a",
  },
  chatListMeta: {
    fontSize: 12,
    color: "#94a3b8",
  },
  renameBtn: {
    padding: "6px 12px",
    borderRadius: 999,
    border: "1px solid #d0d7de",
    background: "#fff",
    cursor: "pointer",
    fontSize: 12,
    color: "#0f172a",
    whiteSpace: "nowrap",
    minWidth: 76,
  },
  chatRowActions: {
    display: "flex",
  },
  contextBox: {
    marginTop: 12,
    padding: 12,
    borderRadius: 14,
    background: "rgba(255,255,255,0.85)",
    color: "#0f172a",
  },
  contextTitle: {
    fontSize: 13,
    marginBottom: 6,
    color: "#475569",
    fontWeight: 600,
  },
  contextChunk: {
    fontSize: 13,
    color: "#0f172a",
    whiteSpace: "pre-wrap",
    marginBottom: 8,
    paddingLeft: 10,
    borderLeft: "3px solid #2563eb",
  },
  contextChunkMeta: {
    display: "flex",
    alignItems: "center",
    gap: 8,
    marginBottom: 4,
  },
  contextSourcePill: {
    fontSize: 11,
    fontWeight: 600,
    padding: "2px 8px",
    borderRadius: 999,
    letterSpacing: 0.2,
  },
  contextScore: {
    fontSize: 11,
    color: "#64748b",
  },
  toggleRow: {
    display: "flex",
    alignItems: "flex-start",
    gap: 8,
    fontSize: 13,
    color: "#0f172a",
    cursor: "pointer",
    lineHeight: 1.4,
  },
  toggleHint: {
    color: "#94a3b8",
    fontSize: 12,
  },
  hintBox: {
    marginTop: "auto",
    padding: "12px 16px",
    borderRadius: 16,
    background: "rgba(37,99,235,0.08)",
    color: "#1e3a8a",
    fontSize: 14,
    lineHeight: 1.35,
    width: 260,
    alignSelf: "flex-start",
  },
};

export default ChatPage;


