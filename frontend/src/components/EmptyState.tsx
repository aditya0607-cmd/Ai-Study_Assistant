import type { ReactNode } from 'react'
import type { NavIcon } from '../types/api'
import { Icon } from './Icon'

export function EmptyState({
  icon = 'spark',
  title,
  description,
  action,
}: {
  icon?: NavIcon
  title: string
  description: string
  action?: ReactNode
}) {
  return (
    <div className="empty-state">
      <span className="empty-icon">
        <Icon name={icon} className="h-5 w-5" />
      </span>
      <h3 className="empty-title">{title}</h3>
      <p className="empty-description">{description}</p>
      {action ? <div className="empty-action">{action}</div> : null}
    </div>
  )
}
