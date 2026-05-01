import { useState } from "react";
import "./App.css";
import ChatPage from "./Chat";
import KbSearchPage from "./KbSearch";
import KnowledgeBasesPage from "./KnowledgeBases";

const TAB_KEY = "kb-tab";

function App() {
  const [tab, setTab] = useState<"chat" | "search" | "kb">(() => {
    if (typeof window === "undefined") {
      return "chat";
    }
    const saved = window.localStorage.getItem(TAB_KEY);
    if (saved === "search" || saved === "kb") {
      return saved;
    }
    return "chat";
  });
  const [selectedKb, setSelectedKb] = useState<string>(() => {
    if (typeof window === "undefined") {
      return "";
    }
    return window.localStorage.getItem("kb-default") || "";
  });

  const handleSelectKb = (uuid: string) => {
    const value = uuid || "";
    setSelectedKb(value);
    if (typeof window !== "undefined") {
      if (value) {
        window.localStorage.setItem("kb-default", value);
      } else {
        window.localStorage.removeItem("kb-default");
      }
    }
  };

  const switchTab = (next: "chat" | "search" | "kb") => {
    setTab(next);
    if (typeof window !== "undefined") {
      window.localStorage.setItem(TAB_KEY, next);
    }
  };

  return (
    <div className="app-shell">
      <header
        style={{
          display: "flex",
          alignItems: "center",
          justifyContent: "space-between",
          padding: "18px 32px",
          borderBottom: "1px solid rgba(148,163,184,0.3)",
          backdropFilter: "blur(6px)",
          width: "100%",
        }}
      >
        <div style={{ fontSize: 20, fontWeight: 600 }}>AtlasKB Studio</div>
        <div style={{ display: "flex", gap: 8 }}>
          <button
            style={tabBtnStyle(tab === "chat")}
            onClick={() => switchTab("chat")}
          >
            Chat
          </button>
          <button
            style={tabBtnStyle(tab === "search")}
            onClick={() => switchTab("search")}
          >
            KB Search
          </button>
          <button
            style={tabBtnStyle(tab === "kb")}
            onClick={() => switchTab("kb")}
          >
            AtlasKB
          </button>
        </div>
        <div style={{ width: 90 }} />
      </header>

      <main className="app-main">
        {tab === "chat" ? (
          <ChatPage
            initialKbUuid={selectedKb}
            onKbChange={handleSelectKb}
          />
        ) : tab === "search" ? (
          <KbSearchPage />
        ) : (
          <KnowledgeBasesPage
            selectedKbUuid={selectedKb}
            onSelectKb={handleSelectKb}
          />
        )}
      </main>
    </div>
  );
}

const tabBtnStyle = (active: boolean): React.CSSProperties => ({
  padding: "8px 18px",
  borderRadius: 999,
  border: "none",
  cursor: "pointer",
  background: active ? "#1d4ed8" : "#e2e8f0",
  color: active ? "#fff" : "#0f172a",
  fontSize: 14,
  boxShadow: active
    ? "0 6px 20px rgba(29,78,216,0.25)"
    : "0 2px 6px rgba(15,23,42,0.1)",
});

export default App;
