import type { DocumentOut } from '../types/api'

export function DocumentSelect({
  documents,
  value,
  onChange,
  includeAll = true,
  id = 'document-select',
  label = 'Document',
}: {
  documents: DocumentOut[]
  value: number | null
  onChange: (value: number | null) => void
  includeAll?: boolean
  id?: string
  label?: string
}) {
  const ready = documents.filter((document) => document.status === 'ready')
  return (
    <div className="field">
      <label className="field-label" htmlFor={id}>
        {label}
      </label>
      <select
        id={id}
        className="text-input"
        value={value === null ? '' : String(value)}
        onChange={(event) =>
          onChange(event.target.value ? Number(event.target.value) : null)
        }
      >
        {includeAll ? <option value="">All documents</option> : null}
        {!includeAll && value === null ? (
          <option value="" disabled>
            Choose a document
          </option>
        ) : null}
        {ready.map((document) => (
          <option key={document.id} value={document.id}>
            {document.original_name}
          </option>
        ))}
      </select>
      {ready.length === 0 ? (
        <p className="field-hint">No indexed documents yet. Upload one in the Library.</p>
      ) : null}
    </div>
  )
}
