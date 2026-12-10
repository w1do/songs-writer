import { useState } from 'react'
import { ApiError, aiApi, songsApi } from '@/api'
import { Button } from '@/components/ui/button'
import { parseLyricsBlocks, sectionKey, spliceLyricsLines, type LyricsBlock } from '@/lib/lyrics'
import { isReferenceFolderErrorCode, type ReferenceFolderErrorCode } from '@/lib/reference'
import { cn } from '@/lib/utils'
import type { ContinueSectionResult, LineAction, LineActionResult } from '@/types'

interface SongLyricsPanelProps {
  songId: string
  lyrics: string
  changedKeys: Set<string>
  onLyricsChange: (lyrics: string) => void
  onReferencesRequired: (code: ReferenceFolderErrorCode) => void
}

interface LineRange {
  start: number
  end: number
}

interface LineFragment {
  lineIndex: number
  text: string
  offset: number
}

interface SuggestionBase {
  variants: string[]
  note: string | null
  referenceNotice: string | null
  referenceWarnings: string[]
  qualityWarnings: string[]
  snapshot: string
}

type SuggestionList = SuggestionBase &
  (
    | { kind: 'line'; from: number; to: number; fragment: LineFragment | null }
    | { kind: 'continue'; insertAt: number }
  )

const LINE_ACTIONS: { action: LineAction; label: string }[] = [
  { action: 'variants', label: 'Варианты' },
  { action: 'rewrite', label: 'Переписать' },
  { action: 'rhyme', label: 'Рифма' },
  { action: 'flow', label: 'Флоу' },
]

const SELECTION_HINT = 'Кликните по строке, чтобы выбрать её. Несколько строк — Shift+клик, фрагмент — выделите мышью.'

function errorMessage(err: unknown): string {
  if (err instanceof ApiError) {
    if (err.code === 'reference_unavailable') {
      return 'Референсы сейчас недоступны: сервис поиска не отвечает. Попробуйте ещё раз позже.'
    }
    return err.message
  }
  return 'Не удалось получить ответ ИИ. Попробуйте ещё раз.'
}

function suggestionBase(
  result: LineActionResult | ContinueSectionResult,
  snapshot: string
): SuggestionBase | null {
  const variants = result.variants.filter((variant) => variant.trim().length > 0)
  if (variants.length === 0) {
    return null
  }
  return {
    variants,
    note: result.note ?? null,
    referenceNotice: result.reference_notice ?? null,
    referenceWarnings: result.reference_warnings ?? [],
    qualityWarnings: result.quality_warnings ?? [],
    snapshot,
  }
}

/** Выделенный мышью фрагмент внутри строки, если он целиком лежит в этой строке. */
function readFragment(element: HTMLElement | null, text: string): { text: string; offset: number } | null {
  const selection = window.getSelection()
  if (!selection || selection.isCollapsed || selection.rangeCount === 0) {
    return null
  }
  const value = selection.toString()
  if (!value.trim() || !text.includes(value)) {
    return null
  }
  const range = selection.getRangeAt(0)
  if (!element || !element.contains(range.startContainer)) {
    return null
  }
  const start = range.startContainer
  const offset =
    start.nodeType === Node.TEXT_NODE && start.textContent === text ? range.startOffset : text.indexOf(value)
  return { text: value, offset }
}

function hasTextSelection(): boolean {
  const selection = window.getSelection()
  return selection !== null && !selection.isCollapsed
}

function sectionBody(block: LyricsBlock): string {
  return block.lines
    .map((line) => line.text)
    .join('\n')
    .trim()
}

function continueInsertAt(block: LyricsBlock): number {
  const content = block.lines.filter((line) => line.text.trim().length > 0)
  if (content.length > 0) {
    return content[content.length - 1].index + 1
  }
  return block.tagIndex === null ? 0 : block.tagIndex + 1
}

export function SongLyricsPanel({
  songId,
  lyrics,
  changedKeys,
  onLyricsChange,
  onReferencesRequired,
}: SongLyricsPanelProps) {
  const [range, setRange] = useState<LineRange | null>(null)
  const [anchor, setAnchor] = useState<number | null>(null)
  const [fragment, setFragment] = useState<LineFragment | null>(null)
  const [pendingAction, setPendingAction] = useState<LineAction | 'continue-section' | null>(null)
  const [applyingVariant, setApplyingVariant] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [suggestions, setSuggestions] = useState<SuggestionList | null>(null)

  const blocks = parseLyricsBlocks(lyrics)
  const rawLines = lyrics.split('\n')
  const applying = applyingVariant !== null

  function clearSelection() {
    setRange(null)
    setAnchor(null)
    setFragment(null)
  }

  function handleError(err: unknown) {
    if (err instanceof ApiError && err.status === 409 && isReferenceFolderErrorCode(err.code)) {
      onReferencesRequired(err.code)
      return
    }
    setError(errorMessage(err))
  }

  function selectLine(index: number, extend: boolean, element: HTMLElement | null) {
    if (pendingAction || applying) {
      return
    }
    setSuggestions(null)
    setError(null)
    if (extend && anchor !== null) {
      setFragment(null)
      setRange({ start: Math.min(anchor, index), end: Math.max(anchor, index) })
      return
    }
    const found = readFragment(element, rawLines[index] ?? '')
    if (!found && element !== null && hasTextSelection()) {
      // Пользователь выделяет текст мышью, а не выбирает строку.
      return
    }
    if (found) {
      setFragment({ lineIndex: index, text: found.text, offset: found.offset })
      setRange({ start: index, end: index })
      setAnchor(index)
      return
    }
    setFragment(null)
    setRange({ start: index, end: index })
    setAnchor(index)
  }

  async function runLineAction(action: LineAction) {
    if (!range || pendingAction) {
      return
    }
    const line = rawLines.slice(range.start, range.end + 1).join('\n')
    if (!line.trim()) {
      return
    }
    const selection = fragment ? fragment.text : null
    setPendingAction(action)
    setError(null)
    setSuggestions(null)
    try {
      const result = await aiApi.lineAction(songId, selection ? { action, line, selection } : { action, line })
      const base = suggestionBase(result, lyrics)
      if (!base) {
        setError('ИИ не вернул варианты. Попробуйте ещё раз.')
        return
      }
      setSuggestions({ ...base, kind: 'line', from: range.start, to: range.end, fragment })
    } catch (err) {
      handleError(err)
    } finally {
      setPendingAction(null)
    }
  }

  async function runContinue(block: LyricsBlock) {
    const body = sectionBody(block)
    if (!body || pendingAction) {
      return
    }
    const section = block.label ? `[${block.label}]\n${body}` : body
    setPendingAction('continue-section')
    setError(null)
    setSuggestions(null)
    try {
      const result = await aiApi.continueSection(songId, section)
      const base = suggestionBase(result, lyrics)
      if (!base) {
        setError('ИИ не вернул варианты. Попробуйте ещё раз.')
        return
      }
      setSuggestions({ ...base, kind: 'continue', insertAt: continueInsertAt(block) })
    } catch (err) {
      handleError(err)
    } finally {
      setPendingAction(null)
    }
  }

  async function applyVariant(variant: string) {
    if (!suggestions || applying) {
      return
    }
    if (lyrics !== suggestions.snapshot) {
      setError('Текст песни изменился. Закройте варианты и запросите новые.')
      return
    }
    let next: string
    if (suggestions.kind === 'continue') {
      next = spliceLyricsLines(lyrics, suggestions.insertAt, 0, variant)
    } else if (suggestions.fragment) {
      const { lineIndex, text, offset } = suggestions.fragment
      const line = rawLines[lineIndex] ?? ''
      const replaced = `${line.slice(0, offset)}${variant}${line.slice(offset + text.length)}`
      next = spliceLyricsLines(lyrics, lineIndex, 1, replaced)
    } else {
      next = spliceLyricsLines(lyrics, suggestions.from, suggestions.to - suggestions.from + 1, variant)
    }
    setApplyingVariant(variant)
    setError(null)
    try {
      const updated = await songsApi.update(songId, { lyrics: next })
      onLyricsChange(updated.lyrics ?? next)
      clearSelection()
      setSuggestions(null)
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Не удалось сохранить текст песни.')
    } finally {
      setApplyingVariant(null)
    }
  }

  function isSelected(index: number): boolean {
    return range !== null && index >= range.start && index <= range.end
  }

  const selectedCount = range ? range.end - range.start + 1 : 0
  const selectionLabel = fragment
    ? `Фрагмент строки: «${fragment.text}»`
    : range
      ? selectedCount === 1
        ? 'Выбрана 1 строка'
        : `Выбрано строк: ${selectedCount}`
      : SELECTION_HINT

  return (
    <div className="flex flex-col gap-4">
      {blocks.map((block, blockIndex) => {
        const body = sectionBody(block)
        const changed = changedKeys.has(sectionKey({ label: block.label, body }))
        return (
          <section
            key={`${blockIndex}-${block.label ?? ''}`}
            className={cn('flex flex-col gap-1 rounded-md p-2', changed && 'bg-primary/10')}
          >
            <div className="flex flex-wrap items-center justify-between gap-2">
              {block.label ? (
                <h3 className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">
                  [{block.label}]
                </h3>
              ) : (
                <span />
              )}
              {body.length > 0 && (
                <Button
                  variant="ghost"
                  size="xs"
                  aria-label={block.label ? `Продолжить секцию ${block.label}` : 'Продолжить текст'}
                  disabled={pendingAction !== null || applying}
                  onClick={() => void runContinue(block)}
                >
                  Продолжить секцию
                </Button>
              )}
            </div>
            <div className="flex flex-col">
              {block.lines.map((line) =>
                line.text.trim() ? (
                  <span
                    key={line.index}
                    role="button"
                    tabIndex={0}
                    aria-pressed={isSelected(line.index)}
                    onClick={(event) => selectLine(line.index, event.shiftKey, event.currentTarget)}
                    onKeyDown={(event) => {
                        if (event.key === 'Enter' || event.key === ' ') {
                          event.preventDefault()
                          selectLine(line.index, event.shiftKey, null)
                        }
                    }}
                    className={cn(
                      'block cursor-pointer rounded px-1 text-sm whitespace-pre-wrap',
                      isSelected(line.index) ? 'bg-primary/10' : 'hover:bg-muted'
                    )}
                  >
                    {line.text}
                  </span>
                ) : (
                  <span key={line.index} aria-hidden="true" className="block h-3" />
                )
              )}
            </div>
          </section>
        )
      })}

      <div className="flex flex-col gap-2 rounded-md border p-3">
        <div className="flex flex-wrap items-center gap-2">
          {LINE_ACTIONS.map(({ action, label }) => (
            <Button
              key={action}
              variant="outline"
              size="sm"
              disabled={!range || pendingAction !== null || applying}
              onClick={() => void runLineAction(action)}
            >
              {label}
            </Button>
          ))}
          {range && (
            <Button
              variant="ghost"
              size="sm"
              disabled={pendingAction !== null || applying}
              onClick={clearSelection}
            >
              Снять выделение
            </Button>
          )}
        </div>
        <p className="text-xs text-muted-foreground">{selectionLabel}</p>
        {pendingAction !== null && (
          <p role="status" className="text-sm text-muted-foreground">
            ИИ подбирает варианты...
          </p>
        )}
      </div>

      {suggestions && (
        <div className="flex flex-col gap-2 rounded-md border p-3">
          <p className="text-xs font-medium text-muted-foreground">
            {suggestions.kind === 'continue' ? 'Варианты продолжения — выберите один' : 'Варианты — выберите один'}
          </p>
          {suggestions.variants.map((variant, index) => (
            <div key={index} className="flex flex-col gap-2 rounded-md border p-3">
              <p className="text-sm whitespace-pre-wrap">{variant}</p>
              <div>
                <Button
                  size="sm"
                  aria-label={`Применить вариант ${index + 1}`}
                  disabled={applying}
                  onClick={() => void applyVariant(variant)}
                >
                  {applyingVariant === variant ? 'Сохраняем...' : 'Применить'}
                </Button>
              </div>
            </div>
          ))}
          {suggestions.note && <p className="text-xs text-muted-foreground">{suggestions.note}</p>}
          {suggestions.qualityWarnings.length > 0 && (
            <div className="flex flex-col gap-1 rounded-md bg-muted/60 px-3 py-2 text-xs text-muted-foreground">
              <p className="text-amber-700 dark:text-amber-400">Замечания ИИ:</p>
              <ul className="list-disc pl-4">
                {suggestions.qualityWarnings.map((warning) => (
                  <li key={warning}>{warning}</li>
                ))}
              </ul>
            </div>
          )}
          {(suggestions.referenceNotice || suggestions.referenceWarnings.length > 0) && (
            <div className="flex flex-col gap-1 rounded-md bg-muted/60 px-3 py-2 text-xs text-muted-foreground">
              {suggestions.referenceNotice && <p>{suggestions.referenceNotice}</p>}
              {suggestions.referenceWarnings.length > 0 && (
                <div className="flex flex-col gap-1">
                  <p className="text-amber-700 dark:text-amber-400">Эти строки похожи на референс — перепишите их:</p>
                  <ul className="list-disc pl-4">
                    {suggestions.referenceWarnings.map((line) => (
                      <li key={line}>{line}</li>
                    ))}
                  </ul>
                </div>
              )}
            </div>
          )}
          <div>
            <Button variant="ghost" size="sm" disabled={applying} onClick={() => setSuggestions(null)}>
              Отменить
            </Button>
          </div>
        </div>
      )}

      {error && (
        <p role="alert" className="text-sm text-destructive">
          {error}
        </p>
      )}
    </div>
  )
}
