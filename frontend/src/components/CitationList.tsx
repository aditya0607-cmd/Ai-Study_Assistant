import type { Citation } from '../types/api'

export function CitationList({
  citations,
  compact = false,
}: {
  citations: Citation[]
  compact?: boolean
}) {
  if (!citations.length) return null
  if (compact) {
    return (
      <div className="citation-row">
        {citations.map((citation) => (
          <span
            key={`${citation.document_id}-${citation.locator}`}
            className="citation-chip"
            title={citation.snippet}
          >
            {citation.document_name} · {citation.locator}
          </span>
        ))}
      </div>
    )
  }
  return (
    <div className="citation-panel">
      <p className="citation-heading">Sources</p>
      <ul className="citation-list">
        {citations.map((citation) => (
          <li key={`${citation.document_id}-${citation.locator}`} className="citation-item">
            <div className="citation-meta">
              <strong>{citation.document_name}</strong>
              <span>{citation.locator}</span>
            </div>
            <p className="citation-snippet">{citation.snippet}</p>
          </li>
        ))}
      </ul>
    </div>
  )
}
