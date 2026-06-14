import {
  ArrowUpRight,
  Brain,
  BriefcaseBusiness,
  Check,
  Cloud,
  GraduationCap,
  Heart,
  LoaderCircle,
  LogOut,
  MapPin,
  MessageCircle,
  Moon,
  Search,
  SlidersHorizontal,
  Sparkles,
  Sun,
  Target,
  UserRound,
  Zap,
} from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";

const API_BASE = import.meta.env.VITE_API_BASE || "";
const SOURCE_LABELS = {
  naukri: "Naukri",
  remoteok: "RemoteOK",
  wellfound: "Wellfound",
};

const emptyMemory = {
  email: "",
  display_name: "",
  target_roles: ["Frontend Engineer"],
  preferred_locations: ["India"],
  skills: ["React", "JavaScript", "TypeScript"],
  qualifications: [],
  hobbies: [],
  work_style: "",
  career_goals: "",
  notes: "",
};

const starterMessages = [
  {
    role: "assistant",
    text: "Hi, what type of jobs are you searching for today?",
  },
];

function App() {
  const memoryReadyRef = useRef(false);
  const queryTouchedRef = useRef(false);
  const [user, setUser] = useState(() => {
    const saved = localStorage.getItem("roleradar:user");
    return saved ? JSON.parse(saved) : null;
  });
  const [theme, setTheme] = useState(() => localStorage.getItem("roleradar:theme") || "light");
  const [memory, setMemory] = useState(emptyMemory);
  const [query, setQuery] = useState("Frontend Engineer in India");
  const [limit, setLimit] = useState(300);
  const [sources, setSources] = useState(["naukri", "remoteok", "wellfound"]);
  const [jobs, setJobs] = useState([]);
  const [career, setCareer] = useState(null);
  const [summary, setSummary] = useState(null);
  const [status, setStatus] = useState("idle");
  const [memoryStatus, setMemoryStatus] = useState("idle");
  const [messages, setMessages] = useState(starterMessages);
  const [chatInput, setChatInput] = useState("");
  const [chatStatus, setChatStatus] = useState("idle");
  const [error, setError] = useState("");

  useEffect(() => {
    localStorage.setItem("roleradar:theme", theme);
  }, [theme]);

  useEffect(() => {
    if (!user) return;
    memoryReadyRef.current = false;
    fetch(`${API_BASE}/api/memory/${encodeURIComponent(user.user_id)}`)
      .then((response) => response.json())
      .then((data) => {
        const nextMemory = {
          ...emptyMemory,
          ...data,
          email: data.email || user.email || "",
          display_name: data.display_name || user.display_name || "",
          target_roles: data.target_roles?.length ? data.target_roles : emptyMemory.target_roles,
          preferred_locations: data.preferred_locations?.length
            ? data.preferred_locations
            : emptyMemory.preferred_locations,
          skills: data.skills?.length ? data.skills : emptyMemory.skills,
        };
        setMemory(nextMemory);
        memoryReadyRef.current = true;
        if (!queryTouchedRef.current && (nextMemory.target_roles?.[0] || nextMemory.preferred_locations?.[0])) {
          const role = nextMemory.target_roles?.[0] || "Frontend Engineer";
          const location = nextMemory.preferred_locations?.[0];
          setQuery(location ? `${role} in ${location}` : role);
        }
      })
      .catch(() => setError("Memory could not be loaded."));
  }, [user]);

  useEffect(() => {
    if (!user || !memoryReadyRef.current) return;
    setMemoryStatus("syncing");
    const timeout = window.setTimeout(async () => {
      try {
        const response = await fetch(`${API_BASE}/api/memory/${encodeURIComponent(user.user_id)}`, {
          method: "PUT",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(memory),
        });
        if (!response.ok) throw new Error(await response.text());
        setMemoryStatus("synced");
      } catch {
        setMemoryStatus("offline");
      }
    }, 900);
    return () => window.clearTimeout(timeout);
  }, [memory, user]);

  const selectedSources = useMemo(
    () => sources.map((source) => SOURCE_LABELS[source]).join(", "),
    [sources],
  );

  function handleSignIn(event) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const email = String(form.get("email") || "").trim();
    const name = String(form.get("name") || "").trim();
    const userId = (email || name || "guest").toLowerCase().replace(/\s+/g, "-");
    const nextUser = { user_id: userId, email, display_name: name };
    queryTouchedRef.current = false;
    localStorage.setItem("roleradar:user", JSON.stringify(nextUser));
    setUser(nextUser);
    setMemory((current) => ({
      ...current,
      email,
      display_name: name,
    }));
  }

  function handleLogout() {
    localStorage.removeItem("roleradar:user");
    queryTouchedRef.current = false;
    setUser(null);
    setJobs([]);
    setCareer(null);
    setSummary(null);
    setMessages(starterMessages);
  }

  function updateMemory(field, value) {
    setMemory((current) => ({ ...current, [field]: value }));
  }

  async function runSearch(event) {
    event?.preventDefault();
    if (!user) return;
    queryTouchedRef.current = true;
    setStatus("searching");
    setError("");
    try {
      const response = await fetch(`${API_BASE}/api/search`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          query,
          user_id: user.user_id,
          limit: Number(limit),
          sources,
          use_ai: true,
          save_csv: true,
        }),
      });
      if (!response.ok) throw new Error(await response.text());
      const data = await response.json();
      if (data.unsupported) {
        setJobs([]);
        setCareer(null);
        setSummary(null);
        setMessages((current) => [
          ...current,
          { role: "user", text: query },
          { role: "assistant", text: data.message },
        ]);
        setStatus("done");
        return;
      }
      setJobs(data.jobs || []);
      setCareer(data.career || null);
      setSummary(data);
      setStatus("done");
    } catch (err) {
      setStatus("idle");
      setError(`Search failed: ${err.message}`);
    }
  }

  async function sendChat(event) {
    event?.preventDefault();
    const message = chatInput.trim();
    if (!message || !user) return;
    setMessages((current) => [...current, { role: "user", text: message }]);
    setChatInput("");
    setChatStatus("thinking");
    try {
      const response = await fetch(`${API_BASE}/api/chat`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ user_id: user.user_id, message }),
      });
      if (!response.ok) throw new Error(await response.text());
      const data = await response.json();
      if (data.memory) setMemory((current) => ({ ...current, ...data.memory }));
      if (data.suggested_query) {
        queryTouchedRef.current = true;
        setQuery(data.suggested_query);
      }
      setMessages((current) => [...current, { role: "assistant", text: data.reply }]);
      setChatStatus("idle");
    } catch (err) {
      setChatStatus("idle");
      setMessages((current) => [
        ...current,
        { role: "assistant", text: "I could not reach the assistant. Try again in a moment." },
      ]);
    }
  }

  function toggleSource(source) {
    setSources((current) => {
      if (current.includes(source)) {
        return current.length === 1 ? current : current.filter((item) => item !== source);
      }
      return [...current, source];
    });
  }

  return (
    <div className="app-shell" data-theme={theme}>
      <Header
        user={user}
        theme={theme}
        onToggleTheme={() => setTheme((current) => (current === "light" ? "dark" : "light"))}
        onLogout={handleLogout}
      />
      {!user && <SignIn onSubmit={handleSignIn} />}

      <main className="main-grid" aria-hidden={!user}>
        <section className="command-section">
          <ProfileCard memory={memory} sources={selectedSources} />

          <form className="search-console" onSubmit={runSearch}>
            <div className="console-head">
              <div>
                <h1>Find jobs that fit you.</h1>
                <p>{career?.headline || "AI search, memory, and scraper results in one workspace."}</p>
              </div>
              <div className="ai-state">
                <Sparkles size={16} />
                DeepSeek
              </div>
            </div>

            <label className="query-box">
              <Search size={20} />
              <input
                value={query}
                onChange={(event) => {
                  queryTouchedRef.current = true;
                  setQuery(event.target.value);
                }}
                placeholder="Frontend Engineer in India"
              />
              <button type="submit" disabled={status === "searching"}>
                {status === "searching" ? <LoaderCircle className="spin" size={17} /> : <Zap size={17} />}
                Search
              </button>
            </label>

            <div className="control-strip">
              <label className="limit-control">
                <SlidersHorizontal size={16} />
                <input
                  type="number"
                  min="1"
                  max="5000"
                  value={limit}
                  onChange={(event) => setLimit(event.target.value)}
                />
              </label>
              <div className="source-toggles">
                {Object.keys(SOURCE_LABELS).map((source) => (
                  <button
                    key={source}
                    type="button"
                    className={sources.includes(source) ? "source-pill active" : "source-pill"}
                    onClick={() => toggleSource(source)}
                  >
                    {sources.includes(source) && <Check size={13} />}
                    {SOURCE_LABELS[source]}
                  </button>
                ))}
              </div>
            </div>
          </form>
        </section>

        {error && <div className="error-banner">{error}</div>}

        <section className="workspace">
          <aside className="side-rail">
            <MemoryPanel
              memory={memory}
              updateMemory={updateMemory}
              status={memoryStatus}
            />
            <ChatPanel
              messages={messages}
              chatInput={chatInput}
              setChatInput={setChatInput}
              sendChat={sendChat}
              status={chatStatus}
            />
          </aside>

          <ResultsPanel
            jobs={jobs}
            status={status}
            summary={summary}
            career={career}
            runSearch={runSearch}
          />
        </section>
      </main>
    </div>
  );
}

function Header({ user, theme, onToggleTheme, onLogout }) {
  return (
    <header className="topbar">
      <div className="brand-lockup">
        <div className="brand-mark">RR</div>
        <span>RoleRadar</span>
      </div>
      <nav className="nav-pills">
        <a href="#jobs">Jobs</a>
        <a href="#memory">Memory</a>
        <a href="#career">Career</a>
      </nav>
      <div className="top-actions">
        <button className="theme-pill" onClick={onToggleTheme} aria-label="Toggle theme">
          {theme === "light" ? <Moon size={14} /> : <Sun size={14} />}
        </button>
        {user && (
          <button className="account-pill" onClick={onLogout}>
            <UserRound size={14} />
            {user.display_name || user.email || "Account"}
            <LogOut size={13} />
          </button>
        )}
      </div>
    </header>
  );
}

function SignIn({ onSubmit }) {
  return (
    <div className="signin-layer">
      <form className="signin-card" onSubmit={onSubmit}>
        <div className="brand-mark large">RR</div>
        <h2>RoleRadar</h2>
        <input name="name" placeholder="Name" autoComplete="name" required />
        <input name="email" placeholder="Email" type="email" autoComplete="email" required />
        <button type="submit">
          <UserRound size={17} />
          Continue
        </button>
      </form>
    </div>
  );
}

function ProfileCard({ memory, sources }) {
  const skills = memory.skills?.slice(0, 3) || [];
  return (
    <aside className="profile-card">
      <div className="profile-logo">RR</div>
      <h2>{memory.display_name || "Personal job radar"}</h2>
      <p>{memory.target_roles?.[0] || "Target role"} / {memory.preferred_locations?.[0] || "Open location"}</p>
      <div className="profile-lines">
        <span><Cloud size={14} /> {sources}</span>
        <span><Brain size={14} /> {skills.length ? skills.join(", ") : "Memory ready"}</span>
      </div>
    </aside>
  );
}

function MemoryPanel({ memory, updateMemory, status }) {
  return (
    <aside className="memory-panel" id="memory">
      <div className="panel-title">
        <Brain size={18} />
        <h2>Memory</h2>
        <span className="sync-state">{status === "syncing" ? "syncing" : status === "offline" ? "local" : "synced"}</span>
      </div>
      <FieldIcon icon={<UserRound size={16} />} label="Name">
        <input value={memory.display_name} onChange={(event) => updateMemory("display_name", event.target.value)} />
      </FieldIcon>
      <FieldIcon icon={<Target size={16} />} label="Target roles">
        <TagInput value={memory.target_roles} onChange={(value) => updateMemory("target_roles", value)} />
      </FieldIcon>
      <FieldIcon icon={<MapPin size={16} />} label="Locations">
        <TagInput value={memory.preferred_locations} onChange={(value) => updateMemory("preferred_locations", value)} />
      </FieldIcon>
      <FieldIcon icon={<Zap size={16} />} label="Skills">
        <TagInput value={memory.skills} onChange={(value) => updateMemory("skills", value)} />
      </FieldIcon>
      <FieldIcon icon={<GraduationCap size={16} />} label="Qualifications">
        <TagInput value={memory.qualifications} onChange={(value) => updateMemory("qualifications", value)} />
      </FieldIcon>
      <FieldIcon icon={<Heart size={16} />} label="Hobbies">
        <TagInput value={memory.hobbies} onChange={(value) => updateMemory("hobbies", value)} />
      </FieldIcon>
      <FieldIcon icon={<BriefcaseBusiness size={16} />} label="Work style">
        <textarea value={memory.work_style} onChange={(event) => updateMemory("work_style", event.target.value)} />
      </FieldIcon>
      <FieldIcon icon={<Target size={16} />} label="Career goals">
        <textarea value={memory.career_goals} onChange={(event) => updateMemory("career_goals", event.target.value)} />
      </FieldIcon>
    </aside>
  );
}

function ChatPanel({ messages, chatInput, setChatInput, sendChat, status }) {
  return (
    <section className="chat-panel">
      <div className="panel-title">
        <MessageCircle size={18} />
        <h2>Assistant</h2>
      </div>
      <div className="chat-thread">
        {messages.slice(-5).map((message, index) => (
          <p key={`${message.role}-${index}`} className={`chat-bubble ${message.role}`}>
            {message.text}
          </p>
        ))}
      </div>
      <form className="chat-form" onSubmit={sendChat}>
        <input
          value={chatInput}
          onChange={(event) => setChatInput(event.target.value)}
          placeholder="Say hi, ask for roles..."
        />
        <button disabled={status === "thinking"}>
          {status === "thinking" ? <LoaderCircle className="spin" size={14} /> : <Sparkles size={14} />}
        </button>
      </form>
    </section>
  );
}

function FieldIcon({ icon, label, children }) {
  return (
    <label className="field">
      <span>{icon}{label}</span>
      {children}
    </label>
  );
}

function TagInput({ value, onChange }) {
  return (
    <input
      value={(value || []).join(", ")}
      onChange={(event) => onChange(splitTags(event.target.value))}
    />
  );
}

function ResultsPanel({ jobs, status, summary, career, runSearch }) {
  const sourceCounts = summary?.source_counts || {};
  return (
    <section className="results-panel" id="jobs">
      <div className="results-head">
        <div>
          <h2>{summary ? `${summary.saved_jobs} jobs found` : "Jobs"}</h2>
          <p>{summary ? summary.parsed.search_label : "Search results will appear here."}</p>
        </div>
        <button className="refresh-button" onClick={runSearch} disabled={status === "searching"}>
          {status === "searching" ? <LoaderCircle className="spin" size={16} /> : <Search size={16} />}
          Run
        </button>
      </div>

      {summary && (
        <div className="source-bar">
          {Object.entries(sourceCounts).map(([source, count]) => (
            <span key={source}>{SOURCE_LABELS[source] || source}: {count}</span>
          ))}
        </div>
      )}

      <div className="job-feed">
        {jobs.slice(0, 80).map((job) => (
          <JobRow key={`${job.source}-${job.url}`} job={job} />
        ))}
        {!jobs.length && (
          <div className="empty-feed">
            <BriefcaseBusiness size={22} />
            <span>No active search yet</span>
          </div>
        )}
      </div>

      <CareerPanel career={career} />
    </section>
  );
}

function JobRow({ job }) {
  return (
    <article className="job-row" tabIndex={0}>
      <CompanyLogo job={job} />
      <div className="job-main">
        <div className="job-title-line">
          <h3>{job.title}</h3>
          <span>{job.company}</span>
        </div>
        <div className="job-tags">
          <span>{job.source}</span>
          <span>{job.location || "Remote"}</span>
          {job.salary && <span>{job.salary}</span>}
          <span>{job.match_score}% match</span>
        </div>
      </div>
      <button className="open-job" onClick={() => window.open(job.url, "_blank", "noopener,noreferrer")}>
        <ArrowUpRight size={17} />
      </button>
      <div className="job-detail-card">
        <div className="detail-head">
          <CompanyLogo job={job} compact />
          <div>
            <strong>{job.title}</strong>
            <span>{job.company}</span>
          </div>
        </div>
        <dl>
          <div><dt>Posted</dt><dd>{job.detail?.posted || job.date_posted || "Not listed"}</dd></div>
          <div><dt>Location</dt><dd>{job.detail?.location || job.location || "Remote"}</dd></div>
          <div><dt>Salary</dt><dd>{job.detail?.salary || job.salary || "Not listed"}</dd></div>
          <div><dt>Skills</dt><dd>{job.detail?.skills || job.skills || "Not listed"}</dd></div>
          <div><dt>Qualification</dt><dd>{job.detail?.qualification || "Not listed"}</dd></div>
        </dl>
        <p className="job-description">{job.detail?.description || job.description || "Open the source listing for the full JD."}</p>
        <p>{job.match_reasons?.join(" / ") || "Relevant title"}</p>
      </div>
    </article>
  );
}

function CompanyLogo({ job, compact = false }) {
  const [failed, setFailed] = useState(false);
  const logo = job.company_logo_url;
  if (logo && !failed) {
    return (
      <div className={compact ? "company-tile compact" : "company-tile"}>
        <img src={logo} alt="" onError={() => setFailed(true)} />
      </div>
    );
  }
  return (
    <div className={compact ? "company-tile compact" : "company-tile"}>
      {initials(job.company)}
    </div>
  );
}

function CareerPanel({ career }) {
  if (!career) return null;
  return (
    <section className="career-panel" id="career">
      <div className="panel-title">
        <Sparkles size={18} />
        <h2>Career</h2>
      </div>
      <h3>{career.headline}</h3>
      <div className="advice-list">
        {career.suggestions?.map((item) => (
          <p key={item}>{item}</p>
        ))}
      </div>
    </section>
  );
}

function splitTags(value) {
  return value
    .split(",")
    .map((item) => item.trim())
    .filter(Boolean);
}

function initials(value) {
  const words = String(value || "Job").split(/\s+/).filter(Boolean);
  return words.slice(0, 2).map((word) => word[0]).join("").toUpperCase();
}

export default App;
