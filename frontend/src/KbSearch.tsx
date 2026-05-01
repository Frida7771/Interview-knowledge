import { useEffect, useMemo, useState } from "react";
import axios from "axios";
import { API_BASE } from "./config";

type SearchHit = {
  kb_uuid: string;
  kb_name?: string;
  doc_uuid: string;
  title?: string;
  title_html?: string | null;
  snippet: string;
  score: number;
  source?: string | null;
};

type KbInfo = {
  uuid: string;
  name: string;
};

type ViewMode = "flat" | "grouped";

const VIEW_MODE_KEY = "kb-search-view-mode";
const INCLUDE_QA_KEY = "kb-search-include-qa";

const KbSearchPage = () => {
  const [query, setQuery] = useState("");
  const [results, setResults] = useState<SearchHit[]>([]);
  const [allKbs, setAllKbs] = useState<KbInfo[]>([]);
  const [selectedKbs, setSelectedKbs] = useState<Set<string>>(new Set());
  const [includeQa, setIncludeQa] = useState<boolean>(() => {
    if (typeof window === "undefined") return false;
    return window.localStorage.getItem(INCLUDE_QA_KEY) === "1";
  });
  const [viewMode, setViewMode] = useState<ViewMode>(() => {
    if (typeof window === "undefined") return "flat";
    return (window.localStorage.getItem(VIEW_MODE_KEY) as ViewMode) || "flat";
  });
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [hasSearched, setHasSearched] = useState(false);

  // Fetch all KBs once for the filter sidebar.
  useEffect(() => {
    let cancelled = false;
    (async () => {
      try {
        const res = await axios.get(`${API_BASE}/api/v1/kb/list?page=1&size=200`);
        if (cancelled) return;
        const list: KbInfo[] = (res.data?.data?.list ?? []).map((k: any) => ({
          uuid: k.uuid,
          name: k.name || "(untitled)",
        }));
        setAllKbs(list);
        setSelectedKbs(new Set(list.map((k) => k.uuid)));
      } catch (e) {
        // non-fatal: filter sidebar will be empty, search still works (all KBs)
      }
    })();
    return () => {
      cancelled = true;
    };
  }, []);

  const persistView = (mode: ViewMode) => {
    setViewMode(mode);
    if (typeof window !== "undefined") window.localStorage.setItem(VIEW_MODE_KEY, mode);
  };

  const persistIncludeQa = (next: boolean) => {
    setIncludeQa(next);
    if (typeof window !== "undefined") {
      window.localStorage.setItem(INCLUDE_QA_KEY, next ? "1" : "0");
    }
  };

  const handleSearch = async () => {
    const q = query.trim();
    if (!q) {
      setError("Enter a query first");
      return;
    }
    setError(null);
    setLoading(true);
    setHasSearched(true);
    try {
      const allSelected = selectedKbs.size === 0 || selectedKbs.size === allKbs.length;
      const body = {
        query: q,
        kb_uuids: allSelected ? null : Array.from(selectedKbs),
        include_qa: includeQa,
        top_k: 50,
      };
      const res = await axios.post(`${API_BASE}/api/v1/kb/search`, body);
      const data = res.data?.data ?? {};
      setResults((data.results || []) as SearchHit[]);
      // refresh KB list from backend response so newly created KBs show up
      // without a page reload
      if (Array.isArray(data.kbs) && data.kbs.length > 0) {
        const fresh: KbInfo[] = data.kbs.map((k: any) => ({
          uuid: k.uuid,
          name: k.name || "(untitled)",
        }));
        setAllKbs((prev) => (prev.length === fresh.length ? prev : fresh));
      }
    } catch (e: any) {
      const msg =
        e?.response?.data?.detail?.msg ||
        e?.response?.data?.detail ||
        e?.response?.data?.msg ||
        e?.message ||
        "Search failed - check the backend logs";
      setError(String(msg));
      setResults([]);
    } finally {
      setLoading(false);
    }
  };

  const onKbToggle = (uuid: string) => {
    setSelectedKbs((prev) => {
      const next = new Set(prev);
      if (next.has(uuid)) next.delete(uuid);
      else next.add(uuid);
      return next;
    });
  };

  const onSelectAll = () => setSelectedKbs(new Set(allKbs.map((k) => k.uuid)));
  const onSelectNone = () => setSelectedKbs(new Set());

  const grouped = useMemo(() => {
    const map = new Map<string, { kb_uuid: string; kb_name: string; hits: SearchHit[] }>();
    for (const r of results) {
      const key = r.kb_uuid;
      if (!map.has(key)) {
        map.set(key, { kb_uuid: key, kb_name: r.kb_name || "(unknown)", hits: [] });
      }
      map.get(key)!.hits.push(r);
    }
    return Array.from(map.values()).sort((a, b) => b.hits[0].score - a.hits[0].score);
  }, [results]);

  return (
    <div style={styles.page}>
      <div style={styles.layout}>
        {/* ===== sidebar ===== */}
        <aside style={styles.sidebar}>
          <div style={styles.sidebarSection}>
            <div style={styles.sidebarTitle}>Knowledge bases</div>
            <div style={styles.sidebarHelper}>
              <button style={styles.linkBtn} onClick={onSelectAll}>
                All
              </button>
              <span style={styles.divider}>·</span>
              <button style={styles.linkBtn} onClick={onSelectNone}>
                None
              </button>
            </div>
            <div style={styles.kbList}>
              {allKbs.length === 0 ? (
                <div style={styles.muted}>No knowledge bases yet.</div>
              ) : (
                allKbs.map((kb) => (
                  <label key={kb.uuid} style={styles.kbItem}>
                    <input
                      type="checkbox"
                      checked={selectedKbs.has(kb.uuid)}
                      onChange={() => onKbToggle(kb.uuid)}
                    />
                    <span style={styles.kbItemLabel} title={kb.name}>
                      {kb.name}
                    </span>
                  </label>
                ))
              )}
            </div>
          </div>

          <div style={styles.sidebarSection}>
            <div style={styles.sidebarTitle}>Filters</div>
            <label style={styles.toggleRow}>
              <input
                type="checkbox"
                checked={includeQa}
                onChange={(e) => persistIncludeQa(e.target.checked)}
              />
              <span>Include auto-saved Q&amp;A</span>
            </label>
            <div style={styles.toggleHint}>
              When off (default), answers automatically saved from chat are
              hidden so they don't drown out original uploads.
            </div>
          </div>
        </aside>

        {/* ===== main column ===== */}
        <section style={styles.mainCol}>
          <div style={styles.headerCard}>
            <h2 style={styles.title}>KB Search</h2>
            <p style={styles.subtitle}>
              Keyword search across every knowledge base you own. Matches are
              highlighted and tagged with their source KB.
            </p>
            <div style={styles.queryRow}>
              <input
                style={styles.searchInput}
                placeholder="Search your knowledge bases…"
                value={query}
                onChange={(e) => setQuery(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === "Enter" && !e.shiftKey) {
                    e.preventDefault();
                    handleSearch();
                  }
                }}
              />
              <button
                style={styles.searchBtn}
                onClick={handleSearch}
                disabled={loading}
              >
                {loading ? "Searching…" : "Search"}
              </button>
            </div>
            <div style={styles.toolbar}>
              <div style={styles.viewToggle}>
                <button
                  style={{
                    ...styles.viewToggleBtn,
                    ...(viewMode === "flat" ? styles.viewToggleBtnActive : {}),
                  }}
                  onClick={() => persistView("flat")}
                >
                  Flat
                </button>
                <button
                  style={{
                    ...styles.viewToggleBtn,
                    ...(viewMode === "grouped" ? styles.viewToggleBtnActive : {}),
                  }}
                  onClick={() => persistView("grouped")}
                >
                  Grouped by KB
                </button>
              </div>
              <div style={styles.summary}>
                {results.length > 0
                  ? `${results.length} match${results.length === 1 ? "" : "es"}`
                  : ""}
              </div>
            </div>
            {error && <div style={styles.error}>{error}</div>}
          </div>

          <div style={styles.resultBox}>
            {!hasSearched && (
              <div style={styles.placeholder}>
                Type a query above and hit Enter to search across your KBs.
              </div>
            )}
            {hasSearched && results.length === 0 && !loading && (
              <div style={styles.placeholder}>
                No matches. Try fewer words, different terms, or toggle
                "Include auto-saved Q&amp;A".
              </div>
            )}
            {viewMode === "flat" &&
              results.map((r, idx) => <ResultItem key={`${r.doc_uuid}-${idx}`} hit={r} />)}
            {viewMode === "grouped" &&
              grouped.map((g) => (
                <div key={g.kb_uuid} style={styles.groupCard}>
                  <div style={styles.groupHeader}>
                    <span style={styles.kbBadge}>{g.kb_name}</span>
                    <span style={styles.groupCount}>
                      {g.hits.length} hit{g.hits.length === 1 ? "" : "s"}
                    </span>
                  </div>
                  {g.hits.map((r, idx) => (
                    <ResultItem key={`${r.doc_uuid}-${idx}`} hit={r} hideKbBadge />
                  ))}
                </div>
              ))}
          </div>
        </section>
      </div>
    </div>
  );
};

const ResultItem = ({ hit, hideKbBadge }: { hit: SearchHit; hideKbBadge?: boolean }) => {
  const isQa = hit.source === "qa";
  const titleText = hit.title || "(untitled)";
  return (
    <div style={styles.resultItem}>
      <div style={styles.resultMeta}>
        {!hideKbBadge && hit.kb_name && (
          <span style={styles.kbBadge} title={hit.kb_uuid}>
            {hit.kb_name}
          </span>
        )}
        {isQa && <span style={styles.qaBadge}>Q&amp;A</span>}
        <span style={styles.score}>score {hit.score.toFixed(2)}</span>
      </div>
      {hit.title_html ? (
        <div
          style={styles.resultTitle}
          dangerouslySetInnerHTML={{ __html: hit.title_html }}
        />
      ) : (
        <div style={styles.resultTitle}>{titleText}</div>
      )}
      <div
        style={styles.snippet}
        dangerouslySetInnerHTML={{ __html: hit.snippet || "" }}
      />
    </div>
  );
};

const styles: Record<string, React.CSSProperties> = {
  page: {
    width: "100%",
    height: "100%",
    display: "flex",
    justifyContent: "center",
    padding: "24px 16px",
    boxSizing: "border-box",
  },
  layout: {
    width: "100%",
    maxWidth: 1280,
    display: "grid",
    gridTemplateColumns: "260px minmax(0, 1fr)",
    gap: 20,
  },
  sidebar: {
    background: "rgba(255,255,255,0.95)",
    borderRadius: 16,
    boxShadow: "0 18px 38px rgba(15,23,42,0.10)",
    padding: 18,
    display: "flex",
    flexDirection: "column",
    gap: 22,
    height: "fit-content",
    position: "sticky",
    top: 24,
  },
  sidebarSection: { display: "flex", flexDirection: "column", gap: 8 },
  sidebarTitle: { fontSize: 13, fontWeight: 600, color: "#0f172a", letterSpacing: 0.2 },
  sidebarHelper: { display: "flex", alignItems: "center", gap: 6, fontSize: 12 },
  linkBtn: {
    background: "transparent",
    border: "none",
    color: "#2563eb",
    cursor: "pointer",
    fontSize: 12,
    padding: 0,
  },
  divider: { color: "#cbd5e1" },
  kbList: {
    display: "flex",
    flexDirection: "column",
    gap: 6,
    maxHeight: 320,
    overflowY: "auto",
    paddingRight: 4,
  },
  kbItem: {
    display: "flex",
    alignItems: "center",
    gap: 8,
    fontSize: 13,
    color: "#0f172a",
    cursor: "pointer",
  },
  kbItemLabel: {
    overflow: "hidden",
    textOverflow: "ellipsis",
    whiteSpace: "nowrap",
  },
  toggleRow: {
    display: "flex",
    alignItems: "center",
    gap: 8,
    fontSize: 13,
    color: "#0f172a",
    cursor: "pointer",
  },
  toggleHint: { fontSize: 11, color: "#64748b", lineHeight: 1.4 },
  muted: { fontSize: 12, color: "#94a3b8" },
  mainCol: { display: "flex", flexDirection: "column", gap: 16, minWidth: 0 },
  headerCard: {
    background: "rgba(255,255,255,0.97)",
    borderRadius: 20,
    boxShadow: "0 20px 45px rgba(15,23,42,0.12)",
    padding: 22,
    display: "flex",
    flexDirection: "column",
    gap: 12,
  },
  title: { margin: 0, fontSize: 22, color: "#0f172a", fontWeight: 600 },
  subtitle: { margin: 0, color: "#475569", fontSize: 13 },
  queryRow: { display: "flex", gap: 8 },
  searchInput: {
    flex: 1,
    padding: "12px 14px",
    borderRadius: 12,
    border: "1px solid #d0d7de",
    fontSize: 14,
    outline: "none",
  },
  searchBtn: {
    padding: "0 22px",
    borderRadius: 12,
    border: "none",
    background: "#2563eb",
    color: "#fff",
    fontSize: 14,
    cursor: "pointer",
    boxShadow: "0 12px 24px rgba(37,99,235,0.30)",
  },
  toolbar: {
    display: "flex",
    justifyContent: "space-between",
    alignItems: "center",
    gap: 12,
  },
  viewToggle: { display: "inline-flex", border: "1px solid #cbd5e1", borderRadius: 999, padding: 2 },
  viewToggleBtn: {
    padding: "6px 14px",
    borderRadius: 999,
    border: "none",
    background: "transparent",
    color: "#475569",
    fontSize: 12,
    cursor: "pointer",
  },
  viewToggleBtnActive: { background: "#0f172a", color: "#fff" },
  summary: { fontSize: 12, color: "#64748b" },
  error: { color: "#dc2626", fontSize: 13 },
  resultBox: { display: "flex", flexDirection: "column", gap: 12 },
  placeholder: {
    textAlign: "center",
    padding: "60px 20px",
    color: "#94a3b8",
    fontSize: 14,
    background: "rgba(255,255,255,0.6)",
    borderRadius: 16,
  },
  resultItem: {
    background: "#fff",
    borderRadius: 14,
    boxShadow: "0 12px 28px rgba(15,23,42,0.08)",
    padding: 16,
    display: "flex",
    flexDirection: "column",
    gap: 6,
  },
  resultMeta: { display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" },
  resultTitle: { fontSize: 15, fontWeight: 600, color: "#0f172a" },
  snippet: { fontSize: 14, color: "#0f172a", lineHeight: 1.55, whiteSpace: "pre-wrap" },
  kbBadge: {
    background: "#1d4ed8",
    color: "#fff",
    padding: "3px 10px",
    borderRadius: 999,
    fontSize: 11,
    fontWeight: 500,
    letterSpacing: 0.2,
  },
  qaBadge: {
    background: "#7c3aed20",
    color: "#7c3aed",
    padding: "3px 10px",
    borderRadius: 999,
    fontSize: 11,
    fontWeight: 500,
  },
  score: { fontSize: 11, color: "#0369a1" },
  groupCard: {
    background: "#f8fafc",
    borderRadius: 16,
    padding: 14,
    display: "flex",
    flexDirection: "column",
    gap: 10,
  },
  groupHeader: {
    display: "flex",
    alignItems: "center",
    justifyContent: "space-between",
    gap: 8,
  },
  groupCount: { fontSize: 12, color: "#64748b" },
};

export default KbSearchPage;
