import { cn } from '@/lib/utils'
import type { ReferenceFolderIndexStatus, ReferenceTextIndexStatus } from '@/types'

type IndexStatus = ReferenceFolderIndexStatus | ReferenceTextIndexStatus

const STATUS_TEXT: Record<IndexStatus, string> = {
  idle: 'Индекс не собран',
  pending: 'Ожидает индексации',
  indexing: 'Индексация...',
  indexed: 'Индексировано',
  error: 'Ошибка индексации',
}

const STATUS_CLASS: Record<IndexStatus, string> = {
  idle: 'bg-muted text-muted-foreground',
  pending: 'bg-muted text-muted-foreground',
  indexing: 'bg-primary/10 text-primary',
  indexed: 'bg-emerald-500/10 text-emerald-700 dark:text-emerald-400',
  error: 'bg-destructive/10 text-destructive',
}

interface ReferenceIndexBadgeProps {
  status: IndexStatus
  className?: string
}

export function ReferenceIndexBadge({ status, className }: ReferenceIndexBadgeProps) {
  return (
    <span
      className={cn(
        'inline-flex items-center rounded-full px-2 py-0.5 text-xs font-medium whitespace-nowrap',
        STATUS_CLASS[status],
        className
      )}
    >
      {STATUS_TEXT[status]}
    </span>
  )
}
