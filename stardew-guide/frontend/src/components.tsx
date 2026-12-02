import type { ReactNode } from 'react'
import type { Hit, QueryDetails, Topic } from './types'
import cropsIcon from './assets/topic-icons/crops.png'
import fishingIcon from './assets/topic-icons/fishing.png'
import bundlesIcon from './assets/topic-icons/bundles.png'
import giftsIcon from './assets/topic-icons/gifts.png'
import seedlingIcon from './assets/topic-icons/seedling.png'
import guideIcon from './assets/topic-icons/guide.png'

export function Icon({ name, size = 20 }: { name: string; size?: number }) {
  const paths: Record<string, ReactNode> = {
    search: <><circle cx="10.5" cy="10.5" r="6.5" /><path d="m16 16 5 5" /></>,
    arrow: <><path d="M7 17 17 7M7 7h10v10" /></>,
    compare: <><path d="M3 7h17l-4-4M21 17H4l4 4M20 7l-4 4M4 17l4-4" /></>,
    book: <><path d="M12 5c-3-3-7-2-10-1v16c4-2 7-2 10 0 3-2 6-2 10 0V4c-3-1-7-2-10 1Z" /><path d="M12 5v15" /></>,
    file: <><path d="M5 2h9l5 5v15H5Z" /><path d="M14 2v6h5M8 12h8M8 16h8" /></>,
    download: <><path d="M12 3v12m-5-5 5 5 5-5M4 15v6h16v-6" /></>,
    chevron: <path d="m6 9 6 6 6-6" />,
    info: <><circle cx="12" cy="12" r="9" /><path d="M12 10v7M12 6v1" /></>,
    close: <path d="m6 6 12 12M18 6 6 18" />,
    check: <path d="m4 12 5 5L20 6" />,
    play: <path d="m8 4 12 8-12 8Z" />,
  }
  return <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">{paths[name] ?? paths.file}</svg>
}

export const topicLabel: Record<string, string> = { all: 'All topics', crops: 'Crops', fishing: 'Fishing', bundles: 'Bundles', gifts: 'Gifts' }
const topicIcons = new Map([
  ['crops', cropsIcon],
  ['fishing', fishingIcon],
  ['bundles', bundlesIcon],
  ['gifts', giftsIcon],
  ['all', seedlingIcon],
])

export function TopicIcon({ topic, large = false }: { topic?: string; large?: boolean }) {
  const icon = (topic && topicIcons.get(topic)) || guideIcon
  return <img className={large ? 'topic-icon large' : 'topic-icon'} src={icon} alt="" aria-hidden="true" />
}
export function Alert({ children, kind = 'error' }: { children: ReactNode; kind?: string }) { return <div className={`notice ${kind}`} role={kind === 'error' ? 'alert' : 'status'}><Icon name="info" /><span>{children}</span></div> }
export function Loading({ label = 'Searching…' }: { label?: string }) { return <div className="loading" role="status"><span className="spinner" />{label}</div> }
export function SourceLink({ href, children = 'Open source' }: { href: string; children?: ReactNode }) {
  return <a className="source-link" href={/^https?:\/\//.test(href) ? href : undefined} target="_blank" rel="noopener noreferrer">{children}<Icon name="arrow" size={15} /></a>
}

export function Highlight({ text, terms }: { text: string; terms: string[] }) {
  const words = [...new Set(terms.filter(term => term.length > 2))].sort((a, b) => b.length - a.length)
  if (!words.length) return <>{text}</>
  const escaped = words.map(term => term.replace(/[.*+?^${}()|[\]\\]/g, '\\$&'))
  const regex = new RegExp(`\\b(${escaped.join('|')})\\b`, 'gi')
  return <>{text.split(regex).map((part, i) => i % 2 ? <mark key={i}>{part}</mark> : part)}</>
}

export function TopicFilters({ value, onChange, disabled = false }: { value: Topic; onChange: (t: Topic) => void; disabled?: boolean }) {
  return <div className="topic-filters" aria-label="Filter by topic">{Object.entries(topicLabel).map(([key, label]) => <button type="button" className={value === key ? 'chip selected' : 'chip'} aria-pressed={value === key} disabled={disabled} onClick={() => onChange(key as Topic)} key={key}>{label}</button>)}</div>
}

export function QueryInspection({ details }: { details: QueryDetails }) {
  return <details className="query-inspection"><summary><Icon name="file" />Inspect executed query</summary><dl>
    <dt>Original question</dt><dd>{details.original}</dd>
    <dt>Retrieval text</dt><dd>{details.retrieval_text || '(no searchable terms)'}{details.removed_question_terms.length > 0 && <small className="rule">Question words removed for both methods: {details.removed_question_terms.join(', ')}</small>}</dd>
    <dt>Lucene query</dt><dd><code>{details.executed}</code></dd>
    <dt>Term weights</dt><dd>Original {details.original_weight}{details.expanded_terms.length > 0 && ` · expansion ${details.expansion_weight}`}</dd>
    <dt>Added terms</dt><dd>{details.expanded_terms.length ? details.expanded_terms.map(term => <span className="rule" key={term.term}><strong>{term.term}</strong> · {term.rule}<small>{term.source}</small></span>) : 'None'}</dd>
    <dt>Lexicon</dt><dd>Version {details.lexicon_version}</dd>
  </dl></details>
}

export function ResultRow({ hit, selected, onSelect, terms, movement }: { hit: Hit; selected?: boolean; onSelect: () => void; terms: string[]; movement?: number | null }) {
  return <article className={`result-row ${selected ? 'active' : ''}`}>
    <span className="rank">{String(hit.rank).padStart(2, '0')}</span>
    <TopicIcon topic={hit.categories[0]} />
    <div className="result-copy"><div className="result-topline"><button type="button" className="result-title" onClick={onSelect} aria-label={`Preview ${hit.title}`}>{hit.title}</button><span className="source-badge">{hit.source_type === 'wiki' ? 'Stardew Valley Wiki' : 'GitHub game data'}</span></div>
      <p className="result-category">{hit.categories.map(t => topicLabel[t] ?? t).join(' / ')}</p>
      <p className="result-excerpt"><Highlight text={hit.snippet} terms={terms} /></p>
      <div className="result-meta"><span>BM25 score {hit.score.toFixed(3)}</span><SourceLink href={hit.source_url} />{movement !== undefined && <span className={`movement ${movement && movement > 0 ? 'up' : ''}`}>{movement === null ? 'New in top results' : movement > 0 ? `↑ ${movement}` : movement < 0 ? `↓ ${-movement}` : '— same rank'}</span>}</div>
    </div>
  </article>
}
