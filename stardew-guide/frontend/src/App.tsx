import { useEffect, useRef, useState } from 'react'
import type { FormEvent } from 'react'
import { api, messageOf } from './api'
import {
  Alert,
  Highlight,
  Icon,
  Loading,
  QueryInspection,
  ResultRow,
  SourceLink,
  TopicFilters,
  TopicIcon,
  topicLabel,
} from './components'
import EvaluationPage from './EvaluationPage'
import type {
  CompareResponse,
  CorpusInfo,
  Document,
  Health,
  Method,
  Page,
  SearchResponse,
  Topic,
} from './types'

const examples = [
  { topic: 'crops', text: 'What summer crops keep producing after harvest?' },
  { topic: 'fishing', text: 'Where can I catch a catfish in spring?' },
  { topic: 'bundles', text: 'What do I need for the spring crops bundle?' },
  { topic: 'gifts', text: 'What presents does Abigail love?' },
]

const methodLabels: Record<Method, string> = { bm25: 'BM25', expanded: 'BM25 + expansion' }
const methods: Method[] = ['bm25', 'expanded']

function getPage(): Page {
  const page = window.location.hash.replace('#', '')
  return page === 'compare' || page === 'evaluation' ? page : 'search'
}

function readLocation(): {
  page: Page
  query: string
  method: Method
  topic: Topic
  resultPage: number
} {
  const params = new URLSearchParams(window.location.search)
  const category = params.get('category')
  const resultPage = Number(params.get('page'))
  return {
    page: getPage(),
    query: params.get('q') ?? '',
    method: params.get('method') === 'bm25' ? 'bm25' : 'expanded',
    topic:
      category === 'crops' ||
      category === 'fishing' ||
      category === 'bundles' ||
      category === 'gifts'
        ? category
        : 'all',
    resultPage: Number.isSafeInteger(resultPage) && resultPage > 0 ? resultPage : 1,
  }
}

function highlightTerms(search: SearchResponse) {
  const details = search.query_details
  return [
    ...details.retrieval_text.split(/\W+/),
    ...details.expanded_terms.map((term) => term.term),
  ]
}

function DocumentPreview({
  doc,
  terms = [],
  compact = false,
}: {
  doc: Document
  terms?: string[]
  compact?: boolean
}) {
  const [expanded, setExpanded] = useState(false)
  useEffect(() => setExpanded(false), [doc.id])
  const body = expanded || compact ? doc.text : doc.text.slice(0, 1600)
  return (
    <section className={`source-preview ${compact ? 'in-dialog' : ''}`} aria-label="Source preview">
      <div className="preview-label">
        <Icon name="book" size={31} />
        <h2>Source preview</h2>
      </div>
      <div className="preview-heading">
        <TopicIcon topic={doc.categories[0]} large />
        <div>
          <h3>{doc.title}</h3>
          <span className="source-badge">
            {doc.source_type === 'wiki' ? 'Stardew Valley Wiki' : 'GitHub game data'}
          </span>
        </div>
      </div>
      <div className="source-text">
        <Highlight text={body} terms={terms} />
        {!expanded && !compact && doc.text.length > 1600 && '…'}
      </div>
      {!compact && doc.text.length > 1600 && (
        <button className="text-button" onClick={() => setExpanded(!expanded)}>
          {expanded ? 'Show shorter preview' : 'Read full indexed text'}{' '}
          <Icon name="chevron" size={15} />
        </button>
      )}
      <div className="preview-action">
        <SourceLink href={doc.source_url}>Read original source</SourceLink>
      </div>
      <details className="provenance">
        <summary>Source & version</summary>
        <dl>
          <dt>Source</dt>
          <dd>
            <a href={doc.source_url} target="_blank" rel="noopener noreferrer">
              {doc.source_url}
            </a>
          </dd>
          <dt>Revision</dt>
          <dd>{doc.revision_or_commit || 'Not supplied by source'}</dd>
          <dt>Game version</dt>
          <dd>{doc.game_version || 'Not verified'}</dd>
          <dt>Retrieved</dt>
          <dd>
            {doc.retrieved_at ? new Date(doc.retrieved_at).toLocaleDateString() : 'Not recorded'}
          </dd>
          <dt>License</dt>
          <dd>{doc.license}</dd>
        </dl>
      </details>
    </section>
  )
}

function PreviewDialog({ doc, onClose }: { doc: Document | null; onClose: () => void }) {
  const ref = useRef<HTMLDialogElement>(null)
  useEffect(() => {
    if (doc) ref.current?.showModal()
    else ref.current?.close()
  }, [doc])
  return (
    <dialog ref={ref} className="preview-dialog" onCancel={onClose} onClose={onClose}>
      <button
        className="dialog-close icon-button"
        aria-label="Close source preview"
        onClick={onClose}
      >
        <Icon name="close" />
      </button>
      {doc && <DocumentPreview doc={doc} compact />}
    </dialog>
  )
}

export default function App() {
  const initial = readLocation()
  const [page, setPage] = useState(initial.page)
  const [query, setQuery] = useState(initial.query)
  const [method, setMethod] = useState<Method>(initial.method)
  const [topic, setTopic] = useState<Topic>(initial.topic)
  const [mobileComparison, setMobileComparison] = useState<Method>('bm25')
  const [health, setHealth] = useState<Health | null>(null)
  const [corpus, setCorpus] = useState<CorpusInfo | null>(null)
  const [connectionError, setConnectionError] = useState('')
  const [result, setResult] = useState<SearchResponse | null>(null)
  const [comparison, setComparison] = useState<CompareResponse | null>(null)
  const [selected, setSelected] = useState<Document | null>(null)
  const [modalDoc, setModalDoc] = useState<Document | null>(null)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const requestId = useRef(0)
  const ready = health?.ready ?? false

  const refreshStatus = async () => {
    try {
      const [nextHealth, nextCorpus] = await Promise.all([
        api<Health>('/health'),
        api<CorpusInfo>('/corpus'),
      ])
      setHealth(nextHealth)
      setCorpus(nextCorpus)
      setConnectionError('')
    } catch (error) {
      setConnectionError(messageOf(error))
    }
  }

  useEffect(() => {
    void refreshStatus()
  }, [])

  async function search(
    text = query,
    nextMethod = method,
    nextTopic = topic,
    nextPage = 1,
    compare = page === 'compare',
  ) {
    if (!text.trim()) {
      setError('Enter a question to search.')
      return
    }
    const id = ++requestId.current
    setBusy(true)
    setError('')
    setQuery(text)
    const params = new URLSearchParams({
      q: text.trim(),
      method: nextMethod,
      category: nextTopic,
      page: String(nextPage),
    })
    window.history.replaceState(
      null,
      '',
      `${window.location.pathname}?${params}#${compare ? 'compare' : 'search'}`,
    )
    try {
      if (compare) {
        const value = await api<CompareResponse>(`/compare?${params}`)
        if (id === requestId.current) setComparison(value)
      } else {
        const value = await api<SearchResponse>(`/search?${params}`)
        if (id === requestId.current) {
          setResult(value)
          setSelected(value.results[0] ?? null)
        }
      }
    } catch (error) {
      if (id === requestId.current) {
        setError(messageOf(error))
        if (compare) setComparison(null)
        else {
          setResult(null)
          setSelected(null)
        }
      }
    } finally {
      if (id === requestId.current) setBusy(false)
    }
  }

  function restoreLocation() {
    const next = readLocation()
    requestId.current++
    setPage(next.page)
    setQuery(next.query)
    setMethod(next.method)
    setTopic(next.topic)
    setBusy(false)
    setError('')
    setResult(null)
    setComparison(null)
    setSelected(null)
    setModalDoc(null)
    if (next.page !== 'evaluation' && ready && next.query.trim()) {
      void search(next.query, next.method, next.topic, next.resultPage, next.page === 'compare')
    }
  }

  useEffect(() => {
    if (ready) restoreLocation()
    window.addEventListener('popstate', restoreLocation)
    return () => window.removeEventListener('popstate', restoreLocation)
  }, [ready])

  function navigate(next: Page) {
    if (next === page) return
    const params = new URLSearchParams({ q: query.trim(), method, category: topic })
    window.history.pushState(null, '', `${window.location.pathname}?${params}#${next}`)
    restoreLocation()
  }

  function submit(event: FormEvent) {
    event.preventDefault()
    void search()
  }
  const current = page === 'compare' ? comparison?.expanded : result
  const terms = current ? highlightTerms(current) : []

  return (
    <div className="app-shell">
      <a
        className="skip-link"
        href="#main"
        onClick={(event) => {
          event.preventDefault()
          document.getElementById('main')?.focus()
        }}
      >
        Skip to main content
      </a>
      <header className="site-header">
        <div className="header-inner">
          <a
            className="brand"
            href="#search"
            onClick={(event) => {
              event.preventDefault()
              navigate('search')
            }}
          >
            <img src="/sprout.svg" alt="" />
            <span>
              <strong>Stardew Guide</strong>
              <em>Wiki Search Assistant</em>
            </span>
          </a>
          <nav aria-label="Main navigation">
            {(['search', 'compare', 'evaluation'] as Page[]).map((item) => (
              <a
                href={`#${item}`}
                key={item}
                aria-current={page === item ? 'page' : undefined}
                onClick={(event) => {
                  event.preventDefault()
                  navigate(item)
                }}
              >
                {item[0].toUpperCase() + item.slice(1)}
              </a>
            ))}
          </nav>
          <div className="header-landscape" aria-hidden="true" />
        </div>
      </header>

      <main id="main" className="main-content" tabIndex={-1}>
        {connectionError && (
          <Alert>
            Could not reach the application: {connectionError}{' '}
            <button className="text-button" onClick={() => void refreshStatus()}>
              Retry connection
            </button>
          </Alert>
        )}
        {health && !health.ready && (
          <Alert kind="warning">
            The search index is not ready. {health.error}{' '}
            <button className="text-button" onClick={() => void refreshStatus()}>
              Check again
            </button>
          </Alert>
        )}
        {page === 'evaluation' ? (
          <EvaluationPage
            ready={health?.ready ?? false}
            writesEnabled={health?.writes_enabled ?? false}
            corpus={corpus}
          />
        ) : (
          <>
            {page === 'compare' ? (
              <div className="page-heading">
                <h1>Compare search methods</h1>
              </div>
            ) : !result && !busy ? (
              <section className="search-intro">
                <h1>Search the Stardew Valley Wiki</h1>
              </section>
            ) : (
              <h1 className="sr-only">Search the Stardew Valley Wiki</h1>
            )}
            <form className="search-form" onSubmit={submit}>
              <div className="search-input-wrap">
                <Icon name="search" size={26} />
                <label htmlFor="search-question" className="sr-only">
                  Your Stardew Valley question
                </label>
                <input
                  id="search-question"
                  type="search"
                  maxLength={500}
                  placeholder="Ask a question in English"
                  value={query}
                  onChange={(event) => setQuery(event.target.value)}
                  autoComplete="off"
                />
              </div>
              <button type="submit" className="primary-button" disabled={busy || !ready}>
                {busy ? 'Searching…' : page === 'compare' ? 'Compare' : 'Search'}
                <Icon name={page === 'compare' ? 'compare' : 'search'} size={19} />
              </button>
            </form>
            <div className="search-toolbar">
              {page === 'search' && (
                <fieldset className="method-switch">
                  <legend className="sr-only">Retrieval method</legend>
                  <span className="control-label">Method</span>
                  {(['bm25', 'expanded'] as Method[]).map((value) => (
                    <label className={method === value ? 'checked' : ''} key={value}>
                      <input
                        type="radio"
                        name="method"
                        value={value}
                        checked={method === value}
                        onChange={() => {
                          setMethod(value)
                          if (result) void search(query, value)
                        }}
                        disabled={busy}
                      />
                      {value === 'bm25' ? 'BM25' : 'BM25 + expansion'}
                    </label>
                  ))}
                </fieldset>
              )}
              {page === 'search' && (
                <button className="outline-button compact" onClick={() => navigate('compare')}>
                  <Icon name="compare" size={18} />
                  Compare methods
                </button>
              )}
              <TopicFilters
                value={topic}
                onChange={(value) => {
                  setTopic(value)
                  if (current) void search(query, method, value)
                }}
                disabled={busy}
              />
            </div>
            {error && <Alert>{error}</Alert>}
            {busy ? (
              <Loading />
            ) : page === 'compare' && comparison ? (
              <>
                <div className="compare-method-switch" role="group" aria-label="Method to display">
                  {methods.map((which) => (
                    <button
                      type="button"
                      key={which}
                      className={mobileComparison === which ? 'chip selected' : 'chip'}
                      aria-pressed={mobileComparison === which}
                      onClick={() => setMobileComparison(which)}
                    >
                      {methodLabels[which]}
                    </button>
                  ))}
                </div>
                <div className="compare-grid">
                  {methods.map((which) => {
                    const data = comparison[which]
                    const added = data.query_details.expanded_terms
                    const highlights = highlightTerms(data)
                    return (
                      <section
                        className={`compare-column ${mobileComparison === which ? 'mobile-active' : ''}`}
                        key={which}
                      >
                        <header>
                          <h2>{methodLabels[which]}</h2>
                          <p>
                            {data.matched_count} {data.matched_count === 1 ? 'match' : 'matches'}
                          </p>
                          {which === 'expanded' &&
                            (added.length ? (
                              <div className="term-list">
                                {added.map((term) => (
                                  <span className="term-chip" key={term.term} title={term.source}>
                                    {term.term}
                                  </span>
                                ))}
                              </div>
                            ) : (
                              <p>No terms added</p>
                            ))}
                        </header>
                        <div>
                          {data.results.length ? (
                            data.results.map((hit) => {
                              const baseline = comparison.bm25.results.find((x) => x.id === hit.id)
                              let movement: number | null | undefined
                              if (which === 'expanded')
                                movement = baseline ? baseline.rank - hit.rank : null
                              return (
                                <ResultRow
                                  key={hit.id}
                                  hit={hit}
                                  onSelect={() => setModalDoc(hit)}
                                  terms={highlights}
                                  movement={movement}
                                />
                              )
                            })
                          ) : (
                            <div className="empty-state">
                              <h3>No matching documents</h3>
                            </div>
                          )}
                        </div>
                      </section>
                    )
                  })}
                </div>
                <div className="compare-details">
                  <QueryInspection details={comparison.bm25.query_details} />
                  <QueryInspection details={comparison.expanded.query_details} />
                </div>
                <p className="subtle-note">
                  Rank changes compare the top 10 results for each method.
                </p>
                <button className="text-button" onClick={() => navigate('evaluation')}>
                  <Icon name="file" />
                  View evaluation
                </button>
              </>
            ) : page === 'search' && result ? (
              <>
                {result.method === 'expanded' && (
                  <div className="expansion-strip">
                    <strong>Added terms</strong>
                    <div className="term-list">
                      {result.query_details.expanded_terms.length ? (
                        result.query_details.expanded_terms.map((term) => (
                          <span
                            className="term-chip"
                            title={`${term.rule}: ${term.source}`}
                            key={term.term}
                          >
                            {term.term}
                          </span>
                        ))
                      ) : (
                        <span className="muted">No additional terms for this question.</span>
                      )}
                    </div>
                    <a
                      href="#query-details"
                      onClick={(event) => {
                        event.preventDefault()
                        const details =
                          document.querySelector<HTMLDetailsElement>('#query-details details')
                        if (details) {
                          details.open = true
                          details.querySelector('summary')?.focus()
                        }
                      }}
                    >
                      <Icon name="file" size={18} />
                      View query
                    </a>
                  </div>
                )}
                <div className="results-summary">
                  <span>
                    {result.matched_count}{' '}
                    {result.matched_count === 1 ? 'matching document' : 'matching documents'}
                  </span>
                  <span>
                    {result.elapsed_ms.toFixed(0)} ms ·{' '}
                    {result.method === 'bm25' ? 'BM25' : 'BM25 + expansion'}
                  </span>
                </div>
                {result.results.length ? (
                  <div className="results-grid">
                    <section className="results-list" aria-label="Ranked search results">
                      {result.results.map((hit) => (
                        <ResultRow
                          key={hit.id}
                          hit={hit}
                          selected={selected?.id === hit.id}
                          onSelect={() => setSelected(hit)}
                          terms={terms}
                        />
                      ))}
                      {result.page_count > 1 && (
                        <nav className="pagination" aria-label="Results pages">
                          <button
                            className="outline-button"
                            disabled={result.page === 1}
                            onClick={() =>
                              void search(result.query, result.method, topic, result.page - 1)
                            }
                          >
                            Previous
                          </button>
                          <span>
                            Page {result.page} of {result.page_count}
                          </span>
                          <button
                            className="outline-button"
                            disabled={result.page === result.page_count}
                            onClick={() =>
                              void search(result.query, result.method, topic, result.page + 1)
                            }
                          >
                            Next
                          </button>
                        </nav>
                      )}
                    </section>
                    {selected && <DocumentPreview doc={selected} terms={terms} />}
                  </div>
                ) : (
                  <div className="empty-state">
                    <Icon name="search" size={40} />
                    <h2>No matches</h2>
                    <p>Try an item name or a shorter question.</p>
                    {topic !== 'all' && (
                      <button
                        className="outline-button"
                        onClick={() => {
                          setTopic('all')
                          void search(result.query, result.method, 'all')
                        }}
                      >
                        Search all topics
                      </button>
                    )}
                  </div>
                )}
                <div id="query-details">
                  <QueryInspection details={result.query_details} />
                </div>
              </>
            ) : (
              <section className="discovery">
                <div className="section-label">
                  <h2>Example searches</h2>
                </div>
                <div className="example-grid">
                  {examples.map((example) => (
                    <button
                      className="example-card"
                      key={example.topic}
                      onClick={() => {
                        setTopic('all')
                        void search(example.text, method, 'all')
                      }}
                      disabled={!health?.ready}
                    >
                      <TopicIcon topic={example.topic} large />
                      <span className="eyebrow">{topicLabel[example.topic]}</span>
                      <strong>{example.text}</strong>
                      <span className="example-arrow">
                        <Icon name="arrow" />
                      </span>
                    </button>
                  ))}
                </div>
              </section>
            )}
          </>
        )}
      </main>
      <footer className="site-footer">
        <div>
          <span className={`status-dot ${health?.ready ? 'ready' : ''}`} />
          {health?.ready ? `${corpus?.document_count ?? 0} indexed documents` : 'Index unavailable'}
          <span className="footer-divider">/</span>Stardew Guide · an independent course project
        </div>
        <details className="corpus-disclosure">
          <summary>
            About this corpus
            <Icon name="chevron" size={14} />
          </summary>
          <div>
            <strong>Indexed sources</strong>
            {corpus?.sources.length ? (
              corpus.sources.map((source, i) => (
                <p key={i}>
                  <SourceLink href={source.url}>{source.name}</SourceLink>
                  <small>{source.license}</small>
                </p>
              ))
            ) : (
              <p>No corpus has been loaded.</p>
            )}
            <p>Game version: {corpus?.game_versions.join(', ') || 'not verified'}. </p>
          </div>
        </details>
      </footer>
      <PreviewDialog doc={modalDoc} onClose={() => setModalDoc(null)} />
    </div>
  )
}
