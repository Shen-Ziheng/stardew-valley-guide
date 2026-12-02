import { useEffect, useRef, useState } from 'react'
import { api, messageOf } from './api'
import { Alert, Icon, Loading, SourceLink, TopicIcon, topicLabel } from './components'
import type { CandidatePool, CorpusInfo, Dataset, Evaluation, Method, QuestionRun } from './types'

function RunRanking({ run }: { run: QuestionRun }) {
  if (!run.ranking.length) return <p>No matches</p>
  return (
    <ol>
      {run.hits
        ? run.hits.map((hit) => (
            <li key={hit.id}>
              <SourceLink href={hit.source_url}>{hit.title}</SourceLink>
            </li>
          ))
        : run.ranking.map((id) => <li key={id}>{id}</li>)}
    </ol>
  )
}

function QuestionSource({ question }: { question: CandidatePool['query'] }) {
  return (
    <p className="subtle-note">
      {question.origin}
      {question.source_url && (
        <>
          {' '}
          · <SourceLink href={question.source_url}>Player discussion</SourceLink>
        </>
      )}
    </p>
  )
}

function ReviewDialog({
  dataset,
  ready,
  onClose,
  onSaved,
}: {
  dataset: Dataset
  ready: boolean
  onClose: () => void
  onSaved: (dataset: Dataset) => void
}) {
  const dialog = useRef<HTMLDialogElement>(null)
  const [qid, setQid] = useState(
    dataset.queries.find((q) => !q.reviewed)?.id ?? dataset.queries[0]?.id ?? '',
  )
  const [pool, setPool] = useState<CandidatePool | null>(null)
  const [grades, setGrades] = useState<Record<string, number>>({})
  const [reviewer, setReviewer] = useState('')
  const [confirmed, setConfirmed] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [message, setMessage] = useState('')
  const version = useRef(0)

  useEffect(() => {
    dialog.current?.showModal()
  }, [])
  useEffect(() => {
    if (!qid || !ready) return
    const id = ++version.current
    setBusy(true)
    setError('')
    setMessage('')
    setPool(null)
    setConfirmed(false)
    api<CandidatePool>(`/datasets/starter/questions/${encodeURIComponent(qid)}/candidates`, {
      method: 'POST',
    })
      .then((value) => {
        if (id === version.current) {
          setPool(value)
          setGrades(
            Object.fromEntries(
              value.candidates.filter((x) => x.grade !== null).map((x) => [x.id, x.grade!]),
            ),
          )
          if (value.review) setReviewer(value.review.reviewer)
        }
      })
      .catch((error) => {
        if (id === version.current) setError(messageOf(error))
      })
      .finally(() => {
        if (id === version.current) setBusy(false)
      })
  }, [qid, ready])

  async function save() {
    setBusy(true)
    setError('')
    setMessage('')
    try {
      const updated = await api<Dataset>(`/datasets/starter/questions/${qid}/review`, {
        method: 'POST',
        body: JSON.stringify({ grades, reviewer, human_confirmed: confirmed }),
      })
      onSaved(updated)
      setMessage('Review saved.')
      const next = updated.queries.find((q) => !q.reviewed)
      if (next) setQid(next.id)
    } catch (error) {
      setError(messageOf(error))
    } finally {
      setBusy(false)
    }
  }

  return (
    <dialog ref={dialog} className="review-dialog" onCancel={onClose} onClose={onClose}>
      <div className="review-header">
        <div>
          <h2>Review relevance</h2>
          <p>0 = unrelated · 1 = partially relevant · 2 = directly answers</p>
        </div>
        <button className="icon-button" aria-label="Close review" onClick={onClose}>
          <Icon name="close" />
        </button>
      </div>
      <div className="review-selector">
        <label htmlFor="review-question">Question</label>
        <select
          id="review-question"
          value={qid}
          onChange={(event) => setQid(event.target.value)}
          disabled={busy}
        >
          {dataset.queries.map((q) => (
            <option value={q.id} key={q.id}>
              {q.reviewed ? '✓ ' : ''}
              {q.id} · {q.text}
            </option>
          ))}
        </select>
      </div>
      <p className="subtle-note">
        Read each source and assign a relevance grade. Results from both methods are mixed and shown
        without their ranks.
      </p>
      {error && <Alert>{error}</Alert>}
      {message && <Alert kind="success">{message}</Alert>}
      {busy && !pool ? (
        <Loading label="Loading the candidate pool…" />
      ) : (
        pool && (
          <>
            <h3 className="review-question">{pool.query.text}</h3>
            <QuestionSource question={pool.query} />
            <div className="review-candidates">
              {pool.candidates.length ? (
                pool.candidates.map((doc) => (
                  <article className="review-candidate" key={doc.id}>
                    <div className="candidate-topline">
                      <h4>{doc.title}</h4>
                      <SourceLink href={doc.source_url} />
                    </div>
                    <details>
                      <summary>Read indexed document</summary>
                      <p className="candidate-text">{doc.text}</p>
                    </details>
                    <fieldset className="grade-choices">
                      <legend>Relevance of {doc.title}</legend>
                      {[0, 1, 2].map((grade) => (
                        <label className={grades[doc.id] === grade ? 'checked' : ''} key={grade}>
                          <input
                            type="radio"
                            name={doc.id}
                            checked={grades[doc.id] === grade}
                            disabled={busy || dataset.status === 'frozen'}
                            onChange={() => setGrades({ ...grades, [doc.id]: grade })}
                          />
                          {grade} · {['Unrelated', 'Partial', 'Direct answer'][grade]}
                        </label>
                      ))}
                    </fieldset>
                  </article>
                ))
              ) : (
                <Alert kind="warning">
                  Neither method found a match. Saving this review records a question with no judged
                  documents.
                </Alert>
              )}
            </div>
            {dataset.status !== 'frozen' && (
              <div className="review-save">
                <label className="field-label">
                  Reviewer name or ID
                  <input
                    value={reviewer}
                    onChange={(event) => setReviewer(event.target.value)}
                    maxLength={100}
                  />
                </label>
                <label className="confirmation">
                  <input
                    type="checkbox"
                    checked={confirmed}
                    onChange={(event) => setConfirmed(event.target.checked)}
                  />
                  I personally reviewed every candidate shown for this question.
                </label>
                <button
                  className="primary-button"
                  onClick={() => void save()}
                  disabled={
                    busy ||
                    !confirmed ||
                    reviewer.trim().length < 2 ||
                    Object.keys(grades).length !== pool.candidates.length
                  }
                >
                  Save review & continue
                  <Icon name="check" />
                </button>
                <span className="muted">
                  {Object.keys(grades).length} / {pool.candidates.length} candidates judged
                </span>
              </div>
            )}
          </>
        )
      )}
    </dialog>
  )
}

export default function EvaluationPage({
  ready,
  writesEnabled,
  corpus,
}: {
  ready: boolean
  writesEnabled: boolean
  corpus: CorpusInfo | null
}) {
  const [dataset, setDataset] = useState<Dataset | null>(null)
  const [runs, setRuns] = useState<Evaluation[]>([])
  const [current, setCurrent] = useState<Evaluation | null>(null)
  const [cutoff, setCutoff] = useState(10)
  const [split, setSplit] = useState('test')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [review, setReview] = useState(false)
  const [showNewVersion, setShowNewVersion] = useState(false)
  const [loading, setLoading] = useState(true)

  useEffect(() => {
    let active = true
    Promise.all([api<Dataset[]>('/datasets'), api<Evaluation[]>('/evaluations')])
      .then(([datasets, reports]) => {
        if (active) {
          setDataset(datasets[0] ?? null)
          setRuns(reports)
          setCurrent(reports[0] ?? null)
        }
      })
      .catch((error) => {
        if (active) setError(messageOf(error))
      })
      .finally(() => {
        if (active) setLoading(false)
      })
    return () => {
      active = false
    }
  }, [])

  const running = runs.find((report) => report.status === 'queued' || report.status === 'running')

  useEffect(() => {
    if (!running) return
    let active = true
    const timer = setInterval(() => {
      api<Evaluation>(`/evaluations/${running.id}`)
        .then((next) => {
          if (active) {
            setCurrent((previous) => (previous?.id === next.id ? next : previous))
            setRuns((previous) => previous.map((run) => (run.id === next.id ? next : run)))
          }
        })
        .catch((error) => {
          if (active) setError(messageOf(error))
        })
    }, 1500)
    return () => {
      active = false
      clearInterval(timer)
    }
  }, [running?.id, running?.status])

  async function run() {
    setBusy(true)
    setError('')
    try {
      const report = await api<Evaluation>('/evaluations', {
        method: 'POST',
        body: JSON.stringify({ dataset_id: 'starter', cutoff, split }),
      })
      setCurrent(report)
      setRuns((previous) => [report, ...previous])
    } catch (error) {
      setError(messageOf(error))
    } finally {
      setBusy(false)
    }
  }
  async function freeze() {
    setBusy(true)
    setError('')
    try {
      setDataset(await api<Dataset>('/datasets/starter/freeze', { method: 'POST' }))
    } catch (error) {
      setError(messageOf(error))
    } finally {
      setBusy(false)
    }
  }
  async function newVersion() {
    setBusy(true)
    setError('')
    try {
      setDataset(await api<Dataset>('/datasets/starter/new-version', { method: 'POST' }))
      setShowNewVersion(false)
    } catch (error) {
      setError(messageOf(error))
    } finally {
      setBusy(false)
    }
  }

  const completed = current?.status === 'completed'
  const earlierCorpus =
    current && corpus?.corpus_sha256 && current.corpus_sha256 !== corpus.corpus_sha256
  const devCount = dataset?.queries.filter((q) => q.split === 'dev').length ?? 0
  const testCount = dataset?.queries.filter((q) => q.split === 'test').length ?? 0
  const splitCount =
    split === 'dev' ? devCount : split === 'test' ? testCount : devCount + testCount
  const canRun =
    ready && writesEnabled && dataset?.status === 'frozen' && splitCount > 0 && !busy && !running
  const format = (value: number | null | undefined) => (value == null ? '—' : value.toFixed(4))
  const reportCutoff = current?.cutoff ?? cutoff
  if (loading) return <Loading label="Loading evaluations…" />
  return (
    <>
      <div className="page-heading">
        <div>
          <div className="heading-with-badge">
            <h1>Evaluation</h1>
            <span className={`quiet-badge ${completed ? 'complete' : ''}`}>
              {current ? current.status[0].toUpperCase() + current.status.slice(1) : 'Not run'}
            </span>
          </div>
          <p>Compare both rankings on the same questions.</p>
        </div>
        <div className="evaluation-action">
          <button className="primary-button" disabled={!canRun} onClick={() => void run()}>
            <Icon name="play" size={18} />
            Run evaluation
          </button>
          {dataset?.status !== 'frozen' && <small>Review and freeze the dataset to begin.</small>}
        </div>
      </div>
      {error && <Alert>{error}</Alert>}
      {current?.status === 'failed' && <Alert>Evaluation failed: {current.error}</Alert>}
      {!writesEnabled && (
        <Alert kind="warning">
          This instance is read-only. Reviews and experiment runs are disabled.
        </Alert>
      )}
      <div className="evaluation-settings">
        <div>
          <span className="control-label">Dataset</span>
          <span className="dataset-name">
            {dataset?.name ?? 'No dataset selected'}
            <small>{dataset && `Version ${dataset.version} · ${dataset.status}`}</small>
          </span>
        </div>
        <div>
          <span className="control-label">Index</span>
          <span className={`index-state ${ready ? 'connected' : ''}`}>
            <span className={`status-dot ${ready ? 'ready' : ''}`} />
            {ready ? `${corpus?.document_count ?? 0} documents` : 'Not connected'}
          </span>
        </div>
        <label>
          <span className="control-label">Split</span>
          <select
            value={split}
            disabled={!!running || busy}
            onChange={(event) => setSplit(event.target.value)}
          >
            <option value="test" disabled={!testCount}>
              Test ({testCount})
            </option>
            <option value="dev" disabled={!devCount}>
              Development ({devCount})
            </option>
            <option value="all">All ({devCount + testCount})</option>
          </select>
        </label>
        <label>
          <span className="control-label">Cutoff</span>
          <select
            value={cutoff}
            disabled={!!running || busy}
            onChange={(event) => setCutoff(Number(event.target.value))}
          >
            <option value={10}>Top 10</option>
            <option value={5}>Top 5</option>
          </select>
        </label>
      </div>
      <div className="evaluation-grid">
        <section>
          <div className="section-label">
            <h2>Retrieval quality</h2>
            {runs.length > 0 && (
              <label className="run-picker">
                <span className="sr-only">Evaluation run</span>
                <select
                  value={current?.id}
                  onChange={(event) =>
                    setCurrent(runs.find((run) => run.id === event.target.value) ?? null)
                  }
                >
                  {runs.map((run) => (
                    <option key={run.id} value={run.id}>
                      {new Date(run.created_at).toLocaleString()} · {run.split} · {run.status}
                    </option>
                  ))}
                </select>
              </label>
            )}
          </div>
          {running && <Loading label="Running evaluation…" />}
          {completed ? (
            <>
              <div className="table-scroll">
                <table className="metrics-table">
                  <caption className="sr-only">Retrieval quality comparison</caption>
                  <thead>
                    <tr>
                      <th scope="col">Method</th>
                      <th scope="col">MRR@{reportCutoff}</th>
                      <th scope="col">nDCG@{reportCutoff}</th>
                      <th scope="col">Questions</th>
                    </tr>
                  </thead>
                  <tbody>
                    {(['bm25', 'expanded'] as Method[]).map((method) => (
                      <tr key={method}>
                        <th scope="row">{method === 'bm25' ? 'BM25' : 'BM25 + expansion'}</th>
                        <td>{format(current.methods?.[method].mrr)}</td>
                        <td>{format(current.methods?.[method].ndcg)}</td>
                        <td>{current.methods?.[method].query_count}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              <p className="subtle-note">
                {`${current.split} split · Dataset v${current.dataset_version}`}
                {earlierCorpus && ' · Earlier corpus'}
              </p>
              <section className="topic-performance">
                <h2>Performance by topic</h2>
                <div className="topic-performance-grid">
                  {['crops', 'fishing', 'bundles', 'gifts'].map((topic) => (
                    <div className="topic-performance-item" key={topic}>
                      <TopicIcon topic={topic} />
                      <span>{topicLabel[topic]}</span>
                      {current.topics?.[topic] && (
                        <small>
                          nDCG {format(current.topics[topic].bm25.ndcg)} →{' '}
                          {format(current.topics[topic].expanded.ndcg)}
                        </small>
                      )}
                    </div>
                  ))}
                </div>
              </section>
            </>
          ) : (
            !running && (
              <p className="subtle-note">
                {current?.status === 'failed'
                  ? 'No metrics for this run.'
                  : 'No evaluation results yet.'}
              </p>
            )
          )}
        </section>
        <aside className="evaluation-setup">
          <Icon name="book" size={27} />
          <h2>Relevance reviews</h2>
          {dataset && (
            <div className="review-progress">
              <strong>
                {dataset.reviewed_queries} of {dataset.query_count}
              </strong>
              <span>questions reviewed</span>
              <progress
                value={dataset.reviewed_queries}
                max={dataset.query_count}
                aria-label="Questions reviewed"
              />
              <button
                className="outline-button"
                onClick={() => setReview(true)}
                disabled={!ready || !writesEnabled}
              >
                {dataset.status === 'frozen' ? 'Inspect labels' : 'Review relevance'}
                <Icon name="arrow" size={16} />
              </button>
              {dataset.status !== 'frozen' && (
                <button
                  className="text-button"
                  onClick={() => void freeze()}
                  disabled={
                    dataset.reviewed_queries !== dataset.query_count ||
                    busy ||
                    !ready ||
                    !writesEnabled
                  }
                >
                  Freeze reviewed dataset
                  <Icon name="check" size={16} />
                </button>
              )}
              <a
                href="/api/datasets/starter/export"
                className="text-button"
                download="stardew-dataset.json"
              >
                Export dataset
                <Icon name="download" size={15} />
              </a>
            </div>
          )}
        </aside>
      </div>
      {completed && (
        <details className="question-results">
          <summary>
            <Icon name="chevron" />
            <strong>Question-level results</strong>
          </summary>
          <div className="table-scroll">
            <table>
              <thead>
                <tr>
                  <th>Question</th>
                  <th>BM25 MRR</th>
                  <th>Expanded MRR</th>
                  <th>BM25 nDCG</th>
                  <th>Expanded nDCG</th>
                </tr>
              </thead>
              <tbody>
                {current.questions?.map((q) => (
                  <tr key={q.id}>
                    <th scope="row">
                      <details className="question-ranking">
                        <summary>{q.query}</summary>
                        <small>
                          {topicLabel[q.topic]} · {q.id}
                        </small>
                        <h3>BM25</h3>
                        <RunRanking run={q.methods.bm25} />
                        <h3>BM25 + expansion</h3>
                        <RunRanking run={q.methods.expanded} />
                      </details>
                    </th>
                    <td>{format(q.methods.bm25.mrr)}</td>
                    <td>{format(q.methods.expanded.mrr)}</td>
                    <td>{format(q.methods.bm25.ndcg)}</td>
                    <td>{format(q.methods.expanded.ndcg)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </details>
      )}
      {completed && (
        <div className="evaluation-bottom">
          <p className="subtle-note">{current.judgment_policy}</p>
          <a className="outline-button" href={`/api/evaluations/${current.id}/export`}>
            <Icon name="download" />
            Export results
          </a>
        </div>
      )}
      {dataset && (
        <details className="dataset-maintenance">
          <summary>Dataset version & reproducibility</summary>
          <p>
            To revise the questions, edit evaluation/questions.json before starting a new version.
            The app archives the current questions and reviews.
          </p>
          {showNewVersion ? (
            <Alert kind="warning">
              The current version will be archived. New labels must be reviewed again.{' '}
              <button className="outline-button" disabled={busy} onClick={() => void newVersion()}>
                Archive and start version {dataset.version + 1}
              </button>
              <button className="text-button" onClick={() => setShowNewVersion(false)}>
                Cancel
              </button>
            </Alert>
          ) : (
            <button
              className="outline-button"
              disabled={!writesEnabled || busy || !!running}
              onClick={() => setShowNewVersion(true)}
            >
              Start a new dataset version
            </button>
          )}
          {completed && (
            <p className="hash-info">
              Index {current.index_id}
              <br />
              Corpus SHA256 {current.corpus_sha256}
            </p>
          )}
        </details>
      )}
      {review && dataset && (
        <ReviewDialog
          dataset={dataset}
          ready={ready}
          onClose={() => setReview(false)}
          onSaved={setDataset}
        />
      )}
    </>
  )
}
