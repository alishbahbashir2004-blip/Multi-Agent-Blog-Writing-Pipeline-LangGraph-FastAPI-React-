import { useState, useEffect, useRef, useCallback } from 'react'
import ReactMarkdown from 'react-markdown'
import remarkGfm from 'remark-gfm'

// ─── constants ──────────────────────────────────────────────────────────────
const TABS = [
  { id: 'plan',     label: '[ PLAN ]',     icon: '📝' },
  { id: 'evidence', label: '[ EVIDENCE ]', icon: '🔍' },
  { id: 'preview',  label: '[ BLOG ]',     icon: '✍️' },
  { id: 'images',   label: '[ IMAGES ]',   icon: '🖼️' },
  { id: 'logs',     label: '[ LOGS ]',     icon: '📜' },
]

const NODE_LABELS = {
  router:                    'routing',
  research:                  'researching',
  orchestrator:              'planning',
  worker:                    'writing',
  merge_content:             'merging',
  decide_images:             'planning images',
  generate_and_place_images: 'generating images',
  reducer:                   'finalising',
  processing:                'processing',
}

const PIPELINE = ['router','research','orchestrator','worker','merge_content','decide_images','generate_and_place_images']

// ─── helpers ────────────────────────────────────────────────────────────────
function safeSlug(title) {
  return title.trim().toLowerCase()
    .replace(/[^a-z0-9 _-]+/g, '')
    .replace(/\s+/g, '_')
    .replace(/^_+|_+$/g, '') || 'blog'
}

function downloadFile(content, filename, mime) {
  const blob = new Blob([content], { type: mime })
  const url  = URL.createObjectURL(blob)
  const a    = document.createElement('a')
  a.href = url; a.download = filename; a.click()
  URL.revokeObjectURL(url)
}

function extractTitle(md, fallback) {
  for (const line of (md || '').split('\n')) {
    if (line.startsWith('# ')) return line.slice(2).trim() || fallback
  }
  return fallback
}

// ─── sub-components ─────────────────────────────────────────────────────────

function GlitchTitle() {
  return (
    <div className="glitch-wrap">
      <h1 className="glitch-title" data-text="BLOG://WRITER">BLOG://WRITER</h1>
      <span className="glitch-sub">LangGraph × Multi-Agent Pipeline</span>
    </div>
  )
}

// Pipeline progress bar
function Pipeline({ doneNodes, activeNode }) {
  return (
    <div className="pipeline">
      {PIPELINE.map((n, i) => {
        const done   = doneNodes.includes(n)
        const active = activeNode === n
        return (
          <div key={n} className={`pipe-step ${done ? 'done' : ''} ${active ? 'active' : ''}`}>
            <div className="pipe-dot">{done ? '✓' : active ? '▶' : '○'}</div>
            <div className="pipe-label">{NODE_LABELS[n] || n}</div>
            {i < PIPELINE.length - 1 && <div className="pipe-line" />}
          </div>
        )
      })}
    </div>
  )
}

// Sidebar past-blogs list
function PastBlogs({ blogs, onLoad }) {
  const [selected, setSelected] = useState(null)
  const [loading, setLoading]   = useState(false)

  async function handleLoad() {
    if (!selected) return
    setLoading(true)
    try {
      const r = await fetch(`/api/blog/${selected}`)
      const d = await r.json()
      onLoad(d)
    } catch(e) {
      console.error(e)
    } finally {
      setLoading(false)
    }
  }

  if (!blogs.length) return <p className="dim-text">No saved blogs found.</p>

  return (
    <div className="past-blogs">
      <div className="blogs-list">
        {blogs.map(b => (
          <div
            key={b.slug}
            className={`blog-item ${selected === b.slug ? 'selected' : ''}`}
            onClick={() => setSelected(b.slug)}
          >
            <span className="blog-item-icon">◈</span>
            <span className="blog-item-title">{b.title}</span>
          </div>
        ))}
      </div>
      <button
        className="btn btn-secondary"
        onClick={handleLoad}
        disabled={!selected || loading}
      >
        {loading ? '⟳ Loading…' : '📂 Load Selected'}
      </button>
    </div>
  )
}

// Plan tab
function PlanTab({ plan }) {
  if (!plan) return <EmptyState icon="◈" msg="No plan yet. Generate a blog first." />

  const tasks = plan.tasks || []
  return (
    <div className="tab-content">
      <div className="plan-meta">
        <div className="meta-card">
          <span className="meta-label">TITLE</span>
          <span className="meta-value neon-g">{plan.blog_title}</span>
        </div>
        <div className="meta-row">
          <div className="meta-card sm">
            <span className="meta-label">AUDIENCE</span>
            <span className="meta-value">{plan.audience}</span>
          </div>
          <div className="meta-card sm">
            <span className="meta-label">TONE</span>
            <span className="meta-value">{plan.tone}</span>
          </div>
          <div className="meta-card sm">
            <span className="meta-label">KIND</span>
            <span className="meta-value neon-c">{plan.blog_kind}</span>
          </div>
        </div>
      </div>

      <div className="section-label">// TASKS</div>
      <div className="tasks-table-wrap">
        <table className="tasks-table">
          <thead>
            <tr>
              <th>#</th>
              <th>Title</th>
              <th>Words</th>
              <th>Research</th>
              <th>Citations</th>
              <th>Code</th>
              <th>Tags</th>
            </tr>
          </thead>
          <tbody>
            {[...tasks].sort((a,b)=>a.id-b.id).map(t => (
              <tr key={t.id}>
                <td className="neon-g">{t.id}</td>
                <td>{t.title}</td>
                <td className="neon-c">{t.target_words}</td>
                <td>{t.requires_research ? <span className="badge badge-g">YES</span> : <span className="badge">NO</span>}</td>
                <td>{t.requires_citations ? <span className="badge badge-g">YES</span> : <span className="badge">NO</span>}</td>
                <td>{t.requires_code ? <span className="badge badge-p">YES</span> : <span className="badge">NO</span>}</td>
                <td className="tags">{(t.tags||[]).map(tag => <span key={tag} className="tag">#{tag}</span>)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      <div className="section-label">// TASK DETAILS</div>
      <div className="task-details">
        {[...tasks].sort((a,b)=>a.id-b.id).map(t => (
          <details key={t.id} className="task-detail">
            <summary><span className="neon-g">[{t.id}]</span> {t.title}</summary>
            <div className="task-detail-body">
              <p className="goal-text"><span className="dim-text">Goal: </span>{t.goal}</p>
              <ul className="bullets">
                {(t.bullets||[]).map((b,i) => <li key={i}>{b}</li>)}
              </ul>
            </div>
          </details>
        ))}
      </div>
    </div>
  )
}

// Evidence tab
function EvidenceTab({ evidence }) {
  if (!evidence?.length) return <EmptyState icon="◉" msg="No evidence (closed-book mode or no Tavily results)." />
  return (
    <div className="tab-content">
      <div className="section-label">// SOURCES  <span className="neon-g">{evidence.length} items</span></div>
      <div className="evidence-list">
        {evidence.map((e, i) => (
          <div key={i} className="evidence-card">
            <div className="ev-num neon-c">[{String(i+1).padStart(2,'0')}]</div>
            <div className="ev-body">
              <a href={e.url} target="_blank" rel="noreferrer" className="ev-title">{e.title || e.url}</a>
              {e.published_at && <span className="ev-date dim-text">{e.published_at}</span>}
              {e.source && <span className="ev-source dim-text">— {e.source}</span>}
              {e.snippet && <p className="ev-snippet">{e.snippet}</p>}
            </div>
          </div>
        ))}
      </div>
    </div>
  )
}

// Markdown preview tab
function PreviewTab({ finalMd, plan }) {
  if (!finalMd) return <EmptyState icon="◎" msg="No content yet. Generate a blog first." />

  const title = plan?.blog_title || extractTitle(finalMd, 'blog')
  const slug  = safeSlug(title)

  // Custom image renderer – rewrite local paths to go through the API
  const imgRenderer = ({ src, alt }) => {
    let resolvedSrc = src || ''
    if (!resolvedSrc.startsWith('http://') && !resolvedSrc.startsWith('https://')) {
      resolvedSrc = '/images/' + resolvedSrc.replace(/^\.?\/?[Ii]mages\//, '')
    }
    return <img src={resolvedSrc} alt={alt || ''} className="md-img" />
  }

  return (
    <div className="tab-content">
      <div className="preview-actions">
        <button className="btn btn-sm" onClick={() => downloadFile(finalMd, `${slug}.md`, 'text/markdown')}>
          ⬇ Download .md
        </button>
      </div>
      <div className="md-render">
        <ReactMarkdown
          remarkPlugins={[remarkGfm]}
          components={{ img: imgRenderer }}
        >
          {finalMd}
        </ReactMarkdown>
      </div>
    </div>
  )
}

// Images tab
function ImagesTab({ imageSpecs }) {
  const [files, setFiles] = useState([])

  // Try to fetch the image list from the backend
  useEffect(() => {
    // We can't list directory from frontend directly,
    // so we rely on imageSpecs from the plan
    if (imageSpecs?.length) {
      setFiles(imageSpecs.map(s => ({
        filename: s.filename,
        alt: s.alt,
        caption: s.caption,
        src: '/images/' + s.filename,
      })))
    }
  }, [imageSpecs])

  if (!files.length && !(imageSpecs?.length)) {
    return <EmptyState icon="◇" msg="No images generated for this blog." />
  }

  return (
    <div className="tab-content">
      <div className="section-label">// GENERATED IMAGES  <span className="neon-g">{files.length} image(s)</span></div>
      {imageSpecs?.length > 0 && (
        <details className="task-detail">
          <summary>Image specs (prompt plan)</summary>
          <pre className="log-text">{JSON.stringify(imageSpecs, null, 2)}</pre>
        </details>
      )}
      <div className="images-grid">
        {files.map((f, i) => (
          <div key={i} className="img-card">
            <img
              src={f.src}
              alt={f.alt}
              className="gen-img"
              onError={(e) => { e.target.style.display='none' }}
            />
            <p className="img-caption dim-text">{f.caption || f.filename}</p>
          </div>
        ))}
      </div>
    </div>
  )
}

// Logs tab
function LogsTab({ logs }) {
  const ref = useRef(null)
  useEffect(() => {
    if (ref.current) ref.current.scrollTop = ref.current.scrollHeight
  }, [logs])

  return (
    <div className="tab-content">
      <div className="section-label">// EVENT LOG  <span className="neon-g">{logs.length} entries</span></div>
      <div className="log-box" ref={ref}>
        {logs.map((l, i) => (
          <div key={i} className={`log-line ${l.type || ''}`}>
            <span className="log-ts dim-text">[{l.ts}]</span>
            {' '}
            {l.type === 'node_done' && <span className="neon-g">▶ {l.node}</span>}
            {l.type === 'final'     && <span className="neon-c">✓ FINAL STATE RECEIVED</span>}
            {l.type === 'error'     && <span className="neon-p">✗ ERROR: {l.message}</span>}
            {l.type === 'done'      && <span className="neon-g">■ STREAM COMPLETE</span>}
            {l.type === 'log'       && <span className="dim-text">{l.msg}</span>}
            {l.type === 'summary'   && (
              <span className="dim-text">
                mode={l.data?.mode || '?'}  evidence={l.data?.evidence_count ?? 0}  tasks={l.data?.task_count ?? 0}  sections={l.data?.sections_done ?? 0}
              </span>
            )}
          </div>
        ))}
        {!logs.length && <span className="dim-text">No events yet.</span>}
      </div>
    </div>
  )
}

function EmptyState({ icon, msg }) {
  return (
    <div className="empty-state">
      <div className="empty-icon">{icon}</div>
      <p>{msg}</p>
    </div>
  )
}

// ─── main App ───────────────────────────────────────────────────────────────
export default function App() {
  const [topic,       setTopic]       = useState('')
  const [asOf,        setAsOf]        = useState(new Date().toISOString().slice(0,10))
  const [generating,  setGenerating]  = useState(false)
  const [activeTab,   setActiveTab]   = useState('plan')
  const [doneNodes,   setDoneNodes]   = useState([])
  const [activeNode,  setActiveNode]  = useState(null)
  const [lastOut,     setLastOut]     = useState(null)
  const [logs,        setLogs]        = useState([])
  const [pastBlogs,   setPastBlogs]   = useState([])
  const [error,       setError]       = useState('')
  const readerRef = useRef(null)

  // Load past blogs on mount
  useEffect(() => {
    fetch('/api/blogs')
      .then(r => r.json())
      .then(setPastBlogs)
      .catch(() => {})
  }, [])

  const addLog = useCallback((entry) => {
    const ts = new Date().toTimeString().slice(0,8)
    setLogs(prev => [...prev.slice(-200), { ...entry, ts }])
  }, [])

  const handleGenerate = useCallback(async () => {
    if (!topic.trim()) { setError('Please enter a topic.'); return }
    setError('')
    setGenerating(true)
    setDoneNodes([])
    setActiveNode(null)
    setLastOut(null)
    setLogs([])

    try {
      const response = await fetch('/api/generate', {
        method:  'POST',
        headers: { 'Content-Type': 'application/json' },
        body:    JSON.stringify({ topic: topic.trim(), as_of: asOf }),
      })

      if (!response.ok) {
        const txt = await response.text()
        throw new Error(`HTTP ${response.status}: ${txt}`)
      }

      const reader  = response.body.getReader()
      const decoder = new TextDecoder()
      readerRef.current = reader

      let buffer = ''

      // eslint-disable-next-line no-constant-condition
      while (true) {
        const { done, value } = await reader.read()
        if (done) break

        buffer += decoder.decode(value, { stream: true })

        // SSE lines are "data: {...}\n\n"
        const parts = buffer.split('\n\n')
        buffer = parts.pop() // last (possibly incomplete) chunk

        for (const part of parts) {
          if (!part.trim()) continue
          const line = part.replace(/^data:\s*/, '')
          if (!line) continue
          let evt
          try { evt = JSON.parse(line) } catch { continue }

          switch (evt.type) {
            case 'node_done':
              setActiveNode(evt.node)
              setDoneNodes(prev => [...new Set([...prev, evt.node])])
              addLog({ type: 'node_done', node: evt.node })
              if (evt.summary) addLog({ type: 'summary', data: evt.summary })
              break

            case 'final':
              setLastOut(evt.data)
              setActiveNode(null)
              addLog({ type: 'final' })
              // refresh past blogs list
              fetch('/api/blogs').then(r=>r.json()).then(setPastBlogs).catch(()=>{})
              break

            case 'error':
              setError(evt.message || 'Unknown error')
              addLog({ type: 'error', message: evt.message })
              break

            case 'done':
              addLog({ type: 'done' })
              break

            case 'log':
              addLog({ type: 'log', msg: evt.msg })
              break

            default:
              break
          }
        }
      }
    } catch (e) {
      if (e.name !== 'AbortError') {
        setError(e.message)
        addLog({ type: 'error', message: e.message })
      }
    } finally {
      readerRef.current = null
      setGenerating(false)
      setActiveNode(null)
    }
  }, [topic, asOf, addLog])

  function handleStop() {
    readerRef.current?.cancel()
    setGenerating(false)
    setActiveNode(null)
  }

  function handleLoadBlog({ markdown, sidecar }) {
    if (sidecar) {
      setLastOut({
        plan:        sidecar.plan,
        evidence:    sidecar.evidence || [],
        image_specs: sidecar.image_specs || [],
        final:       sidecar.final || markdown,
      })
    } else {
      setLastOut({ plan: null, evidence: [], image_specs: [], final: markdown })
    }
    setActiveTab('preview')
  }

  const plan       = lastOut?.plan        ?? null
  const evidence   = lastOut?.evidence    ?? []
  const imageSpecs = lastOut?.image_specs ?? []
  const finalMd    = lastOut?.final       ?? ''

  return (
    <div className="app-shell">
      <div className="bg-3d-grid" />
      <div className="scanlines" />

      {/* ── sidebar ── */}
      <aside className="sidebar">
        <GlitchTitle />

        <div className="sidebar-section">
          <label className="field-label">// TOPIC</label>
          <textarea
            className="topic-input"
            value={topic}
            onChange={e => setTopic(e.target.value)}
            placeholder="Enter your blog topic…"
            rows={5}
            disabled={generating}
          />

          <label className="field-label">// AS OF DATE</label>
          <input
            type="date"
            className="date-input"
            value={asOf}
            onChange={e => setAsOf(e.target.value)}
            disabled={generating}
          />

          {error && <div className="error-banner">⚠ {error}</div>}

          {generating ? (
            <button className="btn btn-stop" onClick={handleStop}>
              ■ STOP
            </button>
          ) : (
            <button className="btn btn-generate" onClick={handleGenerate}>
              <span className="btn-arrow">▶</span> GENERATE BLOG
            </button>
          )}
        </div>

        {generating && (
          <div className="sidebar-section">
            <div className="section-label">// PIPELINE</div>
            <Pipeline doneNodes={doneNodes} activeNode={activeNode} />
            {activeNode && (
              <div className="active-node-label">
                <span className="blink-dot" /> {NODE_LABELS[activeNode] || activeNode}…
              </div>
            )}
          </div>
        )}

        <div className="sidebar-section past-section">
          <div className="section-label">// PAST BLOGS</div>
          <PastBlogs blogs={pastBlogs} onLoad={handleLoadBlog} />
        </div>
      </aside>

      {/* ── main ── */}
      <main className="main-area">
        {/* tab bar */}
        <div className="tab-bar">
          {TABS.map(t => (
            <button
              key={t.id}
              className={`tab-btn ${activeTab === t.id ? 'active' : ''}`}
              onClick={() => setActiveTab(t.id)}
            >
              <span className="tab-icon">{t.icon}</span>
              {t.label}
            </button>
          ))}
        </div>

        {/* tab content */}
        <div className="tab-panel">
          {activeTab === 'plan'     && <PlanTab     plan={plan} />}
          {activeTab === 'evidence' && <EvidenceTab evidence={evidence} />}
          {activeTab === 'preview'  && <PreviewTab  finalMd={finalMd} plan={plan} />}
          {activeTab === 'images'   && <ImagesTab   imageSpecs={imageSpecs} />}
          {activeTab === 'logs'     && <LogsTab     logs={logs} />}
        </div>
      </main>
    </div>
  )
}