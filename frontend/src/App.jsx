import { useEffect, useRef, useState } from "react";

const API_BASE = "http://localhost:8000";
const AUTH_KEY = "context_engine_auth";
const sessionKey = (userId) => `context_engine_session_id_${userId}`;

function getSavedAuth() {
  try { return JSON.parse(localStorage.getItem(AUTH_KEY) || "null"); } catch { return null; }
}

function AuthScreen({ onAuthenticated }) {
  const [mode, setMode] = useState("login");
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);
  const submit = async (event) => {
    event.preventDefault(); setError(""); setLoading(true);
    try {
      const res = await fetch(`${API_BASE}/auth/${mode}`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ username, password }) });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || "Could not sign in.");
      localStorage.setItem(AUTH_KEY, JSON.stringify(data)); onAuthenticated(data);
    } catch (err) { setError(err.message); } finally { setLoading(false); }
  };
  return <main className="auth-page"><form className="auth-card" onSubmit={submit}>
    <p className="eyebrow">Context Engine</p><h1>{mode === "login" ? "Welcome back" : "Create an account"}</h1>
    <p className="auth-copy">Chats and memory stay separate for each local account.</p>
    <label>Username<input value={username} onChange={(e) => setUsername(e.target.value)} minLength="3" required /></label>
    <label>Password<input type="password" value={password} onChange={(e) => setPassword(e.target.value)} minLength="8" required /></label>
    {error && <p className="form-error">{error}</p>}
    <button className="primary" disabled={loading}>{loading ? "Please wait…" : mode === "login" ? "Sign in" : "Create account"}</button>
    <button type="button" className="text-button" onClick={() => { setMode(mode === "login" ? "register" : "login"); setError(""); }}>{mode === "login" ? "Need an account? Register" : "Already have an account? Sign in"}</button>
  </form></main>;
}

export default function App() {
  const [auth, setAuth] = useState(getSavedAuth);
  const [sessionId, setSessionId] = useState(null);
  const [sessions, setSessions] = useState([]);
  const [messages, setMessages] = useState([]);
  const [input, setInput] = useState("");
  const [loading, setLoading] = useState(false);
  const [historyLoading, setHistoryLoading] = useState(false);
  const bottomRef = useRef(null);
  const headers = auth ? { Authorization: `Bearer ${auth.token}` } : {};
  const loadSessions = async () => {
    if (!auth) return [];
    const res = await fetch(`${API_BASE}/context/sessions`, { headers });
    if (res.status === 401) throw new Error("Your sign-in session has expired.");
    if (!res.ok) throw new Error("Could not load chats.");
    const data = await res.json(); setSessions(data.sessions ?? []); return data.sessions ?? [];
  };
  useEffect(() => {
    if (!auth) return;
    setSessionId(localStorage.getItem(sessionKey(auth.user_id)) || null);
    loadSessions().catch(() => { localStorage.removeItem(AUTH_KEY); setAuth(null); });
  }, [auth?.user_id]);
  useEffect(() => {
    if (!auth || !sessionId) { setMessages([]); return; }
    let cancelled = false;
    const loadHistory = async () => { setHistoryLoading(true); try {
      const res = await fetch(`${API_BASE}/context/sessions/${sessionId}/messages`, { headers });
      if (!res.ok) throw new Error("Could not restore this chat.");
      const data = await res.json(); if (!cancelled) setMessages((data.messages ?? []).map(({ role, content, token_count }) => ({ role, text: content, tokenCount: token_count })));
    } catch (err) { if (!cancelled) setMessages([{ role: "assistant", text: err.message }]); } finally { if (!cancelled) setHistoryLoading(false); } };
    loadHistory(); return () => { cancelled = true; };
  }, [auth?.token, sessionId]);
  useEffect(() => { bottomRef.current?.scrollIntoView({ behavior: "smooth" }); }, [messages, loading]);
  const selectSession = (id) => { localStorage.setItem(sessionKey(auth.user_id), id); setSessionId(id); };
  const newChat = async () => {
    try {
      const res = await fetch(`${API_BASE}/context/sessions`, { method: "POST", headers });
      if (!res.ok) throw new Error("Could not create a chat.");
      const session = await res.json();
      setSessions((current) => [session, ...current]);
      selectSession(session.id);
      setMessages([]);
    } catch (err) { setMessages([{ role: "assistant", text: err.message }]); }
  };
  const send = async () => {
    const text = input.trim(); if (!text || loading || historyLoading || !sessionId) return;
    const activeSession = sessionId;
    setMessages((prev) => [...prev, { role: "user", text }]); setInput(""); setLoading(true);
    try {
      const res = await fetch(`${API_BASE}/context/chat`, { method: "POST", headers: { ...headers, "Content-Type": "application/json" }, body: JSON.stringify({ session_id: activeSession, message: text }) });
      const data = await res.json(); if (!res.ok) throw new Error(data.detail || "Could not send message.");
      setMessages((prev) => [...prev, { role: "assistant", text: data.response ?? "(no response)" }]); await loadSessions();
    } catch (err) { setMessages((prev) => [...prev, { role: "assistant", text: `Error: ${err.message}` }]); } finally { setLoading(false); }
  };
  const logout = () => { localStorage.removeItem(AUTH_KEY); setAuth(null); };
  if (!auth) return <AuthScreen onAuthenticated={setAuth} />;
  return <main className="workspace"><aside className="sidebar"><div className="brand">Context Engine</div><button className="new-chat" onClick={newChat}>＋ New chat</button><nav className="session-list"><p className="section-label">Your chats</p>{sessions.length === 0 && <p className="no-sessions">No chats yet</p>}{sessions.map((session) => <button key={session.id} className={`session-item ${session.id === sessionId ? "active" : ""}`} onClick={() => selectSession(session.id)} title={session.title}>{session.title}</button>)}</nav><div className="account"><span>{auth.username}</span><button className="text-button" onClick={logout}>Sign out</button></div></aside><section className="chat-panel"><header className="chat-header"><h1>{sessions.find((session) => session.id === sessionId)?.title || "New chat"}</h1></header><div className="messages">{!sessionId && <div className="empty">Create a new chat to begin.</div>}{historyLoading && <div className="empty">Restoring chat…</div>}{messages.map((message, index) => <div key={index} className={`bubble ${message.role}`}><span className="role">{message.role === "user" ? "You" : "Assistant"}</span><p>{message.text}</p>{message.tokenCount != null && <small>≈ {message.tokenCount} estimated tokens</small>}</div>)}{loading && <div className="bubble assistant"><span className="role">Assistant</span><p>Thinking…</p></div>}<div ref={bottomRef} /></div><div className="input-row"><textarea value={input} onChange={(e) => setInput(e.target.value)} onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); send(); } }} placeholder="Write a message…" /><button className="primary" onClick={send} disabled={!input.trim() || loading || historyLoading || !sessionId}>Send</button></div></section></main>;
}
