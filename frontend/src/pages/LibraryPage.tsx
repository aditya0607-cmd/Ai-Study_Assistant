import { useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import { ApiError } from '../api/client'
import { EmptyState } from '../components/EmptyState'
import { ErrorNotice, Spinner } from '../components/Feedback'
import { Icon } from '../components/Icon'
import { PageHeading } from '../components/PageHeading'
import { StatusBadge } from '../components/StatusBadge'
import {
  useDeleteDocument,
  useDocuments,
  useReindexDocument,
  useUploadDocument,
} from '../hooks/useDocuments'
import { formatBytes, formatDate } from '../lib/format'

const ACCEPTED = '.pdf,.docx,.pptx,.txt,.md'
const MAX_BYTES = 20 * 1024 * 1024

export function LibraryPage() {
  const documents = useDocuments()
  const upload = useUploadDocument()
  const remove = useDeleteDocument()
  const reindex = useReindexDocument()
  const input = useRef<HTMLInputElement>(null)
  const [dragging, setDragging] = useState(false)
  const [notice, setNotice] = useState<string | null>(null)
  const [uploadError, setUploadError] = useState<string | null>(null)

  async function send(file: File) {
    setUploadError(null)
    setNotice(null)
    if (file.size > MAX_BYTES) {
      setUploadError('Files must be 20 MB or smaller.')
      return
    }
    try {
      const result = await upload.mutateAsync(file)
      setNotice(result.message)
    } catch (error) {
      setUploadError(
        error instanceof ApiError ? error.message : 'The upload failed. Try again.',
      )
    } finally {
      if (input.current) input.current.value = ''
    }
  }

  function deleteDocument(id: number, name: string) {
    if (!window.confirm(`Delete "${name}" and its index? This cannot be undone.`)) {
      return
    }
    remove.mutate(id)
  }

  const list = documents.data?.documents ?? []

  return (
    <>
      <PageHeading
        eyebrow="Sources"
        title="Library"
        description="Upload PDFs, DOCX, PPTX, TXT, or Markdown and turn them into searchable study material."
        actions={
          <button
            type="button"
            className="primary-button"
            onClick={() => input.current?.click()}
            disabled={upload.isPending}
          >
            <Icon name="upload" className="h-4 w-4" />
            {upload.isPending ? 'Uploading…' : 'Upload document'}
          </button>
        }
      />

      <input
        ref={input}
        type="file"
        accept={ACCEPTED}
        className="hidden"
        onChange={(event) => {
          const file = event.target.files?.[0]
          if (file) void send(file)
        }}
      />

      <section
        className={`dropzone${dragging ? ' is-dragging' : ''}`}
        onDragOver={(event) => {
          event.preventDefault()
          setDragging(true)
        }}
        onDragLeave={() => setDragging(false)}
        onDrop={(event) => {
          event.preventDefault()
          setDragging(false)
          const file = event.dataTransfer.files?.[0]
          if (file) void send(file)
        }}
        aria-label="Upload dropzone"
      >
        <span className="dropzone-icon">
          {upload.isPending ? <Spinner /> : <Icon name="upload" className="h-5 w-5" />}
        </span>
        <div>
          <p className="dropzone-title">
            {upload.isPending ? 'Uploading and queueing…' : 'Drop a file here'}
          </p>
          <p className="dropzone-description">
            PDF, DOCX, PPTX, TXT, or MD · up to 20 MB. Re-uploading an identical
            file reuses its existing index.
          </p>
        </div>
      </section>

      {uploadError ? <ErrorNotice message={uploadError} /> : null}
      {notice ? (
        <p className="success-notice" role="status">
          {notice}
        </p>
      ) : null}

      <div className="section-heading">
        <div>
          <h2 className="section-title">Your documents</h2>
          <p className="section-description">
            {documents.data
              ? `${documents.data.total} document${documents.data.total === 1 ? '' : 's'} in the library`
              : 'Loading your library…'}
          </p>
        </div>
        {documents.isFetching && !documents.isLoading ? (
          <span className="subtle-status">Refreshing…</span>
        ) : null}
      </div>

      {documents.isError ? (
        <ErrorNotice
          message={
            documents.error instanceof ApiError
              ? documents.error.message
              : 'Could not load the library.'
          }
          onRetry={() => void documents.refetch()}
        />
      ) : null}

      {documents.isLoading ? (
        <div className="document-list">
          {[0, 1].map((item) => (
            <div key={item} className="document-card">
              <div className="skeleton-line w-1/3" />
              <div className="skeleton-line mt-3 w-2/3" />
            </div>
          ))}
        </div>
      ) : null}

      {!documents.isLoading && !documents.isError && list.length === 0 ? (
        <EmptyState
          icon="library"
          title="Your library is empty"
          description="Upload a lecture PDF, slide deck, or notes file. It will be extracted, chunked, and embedded locally so every study tool can cite it."
          action={
            <button
              type="button"
              className="primary-button"
              onClick={() => input.current?.click()}
            >
              <Icon name="upload" className="h-4 w-4" />
              Upload your first document
            </button>
          }
        />
      ) : null}

      <div className="document-list">
        {list.map((document) => (
          <article key={document.id} className="document-card">
            <div className="document-main">
              <div className="document-file">
                <span className="file-badge">{document.file_type}</span>
                <div className="min-w-0">
                  <h3 className="document-name" title={document.original_name}>
                    {document.original_name}
                  </h3>
                  <p className="document-meta">
                    {formatBytes(document.size_bytes)} · added{' '}
                    {formatDate(document.created_at)}
                    {document.page_count
                      ? ` · ${document.page_count} ${document.page_count === 1 ? 'page' : 'pages'}`
                      : ''}
                    {document.chunk_count
                      ? ` · ${document.chunk_count} chunks`
                      : ''}
                  </p>
                </div>
              </div>
              <div className="document-actions">
                <StatusBadge status={document.status} />
                {document.status === 'ready' ? (
                  <Link to={`/study?document=${document.id}`} className="text-link">
                    Study
                  </Link>
                ) : null}
                <button
                  type="button"
                  className="text-link"
                  onClick={() => reindex.mutate(document.id)}
                  disabled={reindex.isPending}
                >
                  Re-index
                </button>
                <button
                  type="button"
                  className="text-link is-danger"
                  onClick={() => deleteDocument(document.id, document.original_name)}
                  disabled={remove.isPending}
                >
                  Delete
                </button>
              </div>
            </div>

            {document.status === 'processing' || document.status === 'queued' ? (
              <div className="index-progress" aria-live="polite">
                <span className="index-progress-bar" />
                <span>
                  {document.status === 'queued'
                    ? 'Queued for indexing…'
                    : 'Extracting text and embedding chunks…'}
                </span>
              </div>
            ) : null}

            {document.status === 'failed' ? (
              <p className="document-error">
                {document.error_message ?? 'Indexing failed. Try re-indexing.'}
              </p>
            ) : null}

            {document.topics.length ? (
              <div className="topic-row">
                {document.topics.slice(0, 6).map((topic) => (
                  <span key={topic} className="topic-chip">
                    {topic}
                  </span>
                ))}
              </div>
            ) : null}
          </article>
        ))}
      </div>

      <div className="privacy-note">
        <strong className="font-semibold">Privacy notice:</strong> uploaded text
        is processed by NVIDIA&apos;s trial API, which may record inputs and
        outputs. Do not upload private or sensitive documents.
      </div>
    </>
  )
}
