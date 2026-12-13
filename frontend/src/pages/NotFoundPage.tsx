import { Link } from 'react-router-dom'

export function NotFoundPage() {
  return (
    <section className="not-found-card">
      <p className="not-found-code">404</p>
      <h1 className="not-found-title">Page not found</h1>
      <p className="not-found-description">
        That page does not exist in this workspace.
      </p>
      <Link to="/" className="primary-button">
        Back to dashboard
      </Link>
    </section>
  )
}
