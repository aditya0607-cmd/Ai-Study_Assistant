export function StatusBadge({ status }: { status: string }) {
  const normalised = status.toLowerCase()
  return (
    <span className={`status-badge is-${normalised}`}>
      {normalised === 'processing' ? (
        <span className="status-badge-dot" aria-hidden="true" />
      ) : null}
      {normalised === 'true_false' ? 'true / false' : normalised.replace('_', ' ')}
    </span>
  )
}
