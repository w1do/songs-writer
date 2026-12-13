import { useEffect, useId, useRef, useState } from 'react'
import { ArrowDown, ArrowUp, Loader2, Plus, Sparkles, Trash2, Wand2 } from 'lucide-react'
import { ApiError, sceneApi } from '@/api'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { Textarea } from '@/components/ui/textarea'
import { isReferenceFolderErrorCode, type ReferenceFolderErrorCode } from '@/lib/reference'
import {
  SCENE_DESCRIPTION_MAX,
  SCENE_MAX_STEPS,
  SCENE_STEP_TYPES,
  readSceneError,
  sceneBlockerMessage,
  sceneStepTag,
  sceneStepTitle,
  type SceneState,
} from '@/lib/scene'
import { cn } from '@/lib/utils'
import type { Scene, SceneGenerateMode, SceneStep, SceneStepInput, SceneStepType } from '@/types'

const AUTOSAVE_DELAY_MS = 800

interface SceneBuilderProps {
  songId: string
  hasLyrics: boolean
  onLyricsChange: (lyrics: string) => void
  onReferencesRequired: (code: ReferenceFolderErrorCode) => void
  onSceneStateChange: (state: SceneState) => void
}

interface DraftStep {
  key: string
  id: number | null
  type: SceneStepType
  description: string
  blockText: string | null
}

type SaveState = 'idle' | 'saving' | 'saved' | 'error'

interface ImprovePreview {
  key: string
  original: string
  improved: string
}

interface StepNotice {
  key: string
  message: string
}

function toDraft(step: SceneStep): DraftStep {
  return {
    key: `server-${step.id}`,
    id: step.id,
    type: step.type,
    description: step.description,
    blockText: step.block_text,
  }
}

function toInput(step: DraftStep): SceneStepInput {
  return step.id === null
    ? { type: step.type, description: step.description }
    : { id: step.id, type: step.type, description: step.description }
}

/** Переносит id и сгенерированные блоки из ответа PUT, не трогая введённые описания. */
function mergeSavedSteps(current: DraftStep[], keys: string[], saved: SceneStep[]): DraftStep[] {
  const savedByKey = new Map<string, SceneStep>()
  keys.forEach((key, index) => {
    const savedStep = saved[index]
    if (savedStep) {
      savedByKey.set(key, savedStep)
    }
  })
  return current.map((step) => {
    const savedStep = savedByKey.get(step.key)
    if (!savedStep || savedStep.type !== step.type) {
      return step
    }
    return { ...step, id: savedStep.id, blockText: savedStep.block_text }
  })
}

function errorMessage(err: unknown): string {
  if (err instanceof ApiError) {
    if (err.code === 'reference_unavailable') {
      return 'Референсы сейчас недоступны: сервис поиска не отвечает. Попробуйте ещё раз позже.'
    }
    if (err.status === 502) {
      return 'ИИ не ответил. Попробуйте ещё раз — готовые блоки сохранены.'
    }
    return err.message
  }
  return 'Не удалось получить ответ ИИ. Попробуйте ещё раз.'
}

function improveErrorMessage(err: unknown): string {
  if (err instanceof ApiError) {
    if (err.status === 502) {
      return 'ИИ не смог улучшить описание. Исходный текст не изменён — попробуйте ещё раз.'
    }
    return err.message
  }
  return 'Не удалось улучшить описание. Исходный текст не изменён.'
}

export function SceneBuilder({
  songId,
  hasLyrics,
  onLyricsChange,
  onReferencesRequired,
  onSceneStateChange,
}: SceneBuilderProps) {
  const [steps, setSteps] = useState<DraftStep[]>([])
  const [loading, setLoading] = useState(true)
  const [loadError, setLoadError] = useState<string | null>(null)
  const [required, setRequired] = useState(false)
  const [saveState, setSaveState] = useState<SaveState>('idle')
  const [saveError, setSaveError] = useState<string | null>(null)
  const [showEmptyHighlights, setShowEmptyHighlights] = useState(false)
  const [pendingGenerate, setPendingGenerate] = useState(false)
  const [generateError, setGenerateError] = useState<string | null>(null)
  const [resumeAvailable, setResumeAvailable] = useState(false)
  const [regeneratingKey, setRegeneratingKey] = useState<string | null>(null)
  const [stepNotice, setStepNotice] = useState<StepNotice | null>(null)
  const [improvingKey, setImprovingKey] = useState<string | null>(null)
  const [improvePreview, setImprovePreview] = useState<ImprovePreview | null>(null)
  const [improveNotice, setImproveNotice] = useState<StepNotice | null>(null)

  const reasonId = useId()

  const stepsRef = useRef<DraftStep[]>([])
  const editVersionRef = useRef(0)
  const savedVersionRef = useRef(0)
  const saveTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null)
  const saveChainRef = useRef<Promise<void>>(Promise.resolve())
  const keyCounterRef = useRef(0)
  const mountedRef = useRef(true)
  const generatingRef = useRef(false)
  const notifyRef = useRef(onSceneStateChange)

  function applySteps(next: DraftStep[]) {
    stepsRef.current = next
    setSteps(next)
  }

  useEffect(() => {
    notifyRef.current = onSceneStateChange
  }, [onSceneStateChange])

  useEffect(() => {
    mountedRef.current = true
    let active = true
    sceneApi.get(songId).then(
      (loaded) => {
        if (!active) {
          return
        }
        setRequired(loaded.required)
        applySteps(loaded.steps.map(toDraft))
        setLoading(false)
      },
      (err: unknown) => {
        if (!active) {
          return
        }
        setLoadError(err instanceof ApiError ? err.message : 'Не удалось загрузить сцену трека.')
        setLoading(false)
      }
    )
    return () => {
      active = false
      mountedRef.current = false
      if (saveTimerRef.current) {
        clearTimeout(saveTimerRef.current)
        saveTimerRef.current = null
      }
    }
  }, [songId])

  const canAddStep = !loading && !loadError && steps.length < SCENE_MAX_STEPS
  const isComplete = steps.length > 0 && steps.every((step) => step.description.trim().length > 0)
  const hasBlocks = steps.some((step) => Boolean(step.blockText && step.blockText.trim()))
  const canGenerate = !loading && !loadError && isComplete
  const missingLabels = steps.flatMap((step, index) =>
    step.description.trim() ? [] : [sceneStepTitle(index + 1, step.type)]
  )

  useEffect(() => {
    notifyRef.current({ required, isComplete })
  }, [required, isComplete])

  function scheduleAutosave() {
    if (saveTimerRef.current) {
      clearTimeout(saveTimerRef.current)
    }
    saveTimerRef.current = setTimeout(() => {
      saveTimerRef.current = null
      void enqueueSave()
    }, AUTOSAVE_DELAY_MS)
  }

  function enqueueSave(): Promise<void> {
    const next = saveChainRef.current.then(() => performSave())
    saveChainRef.current = next
    return next
  }

  async function performSave(): Promise<void> {
    if (editVersionRef.current === savedVersionRef.current) {
      return
    }
    const drafts = stepsRef.current
    const keys = drafts.map((step) => step.key)
    const body = drafts.map(toInput)
    const version = editVersionRef.current
    if (mountedRef.current) {
      setSaveState('saving')
      setSaveError(null)
    }
    try {
      const saved = await sceneApi.save(songId, body)
      savedVersionRef.current = version
      if (!mountedRef.current) {
        return
      }
      applySteps(mergeSavedSteps(stepsRef.current, keys, saved.steps))
      setRequired(saved.required)
      setSaveState(editVersionRef.current === version ? 'saved' : 'saving')
    } catch (err) {
      if (!mountedRef.current) {
        return
      }
      setSaveState('error')
      setSaveError(err instanceof ApiError ? err.message : 'Не удалось сохранить сцену.')
    }
  }

  /** Дожидается сохранения последней версии сцены перед запросом к ИИ. */
  async function flushSave(): Promise<boolean> {
    if (saveTimerRef.current) {
      clearTimeout(saveTimerRef.current)
      saveTimerRef.current = null
    }
    if (editVersionRef.current === savedVersionRef.current) {
      return true
    }
    await enqueueSave()
    return editVersionRef.current === savedVersionRef.current
  }

  function addStep(type: SceneStepType) {
    if (stepsRef.current.length >= SCENE_MAX_STEPS) {
      return
    }
    keyCounterRef.current += 1
    editVersionRef.current += 1
    applySteps([
      ...stepsRef.current,
      { key: `local-${keyCounterRef.current}`, id: null, type, description: '', blockText: null },
    ])
    scheduleAutosave()
  }

  function removeStep(key: string) {
    editVersionRef.current += 1
    applySteps(stepsRef.current.filter((step) => step.key !== key))
    if (improvePreview?.key === key) {
      setImprovePreview(null)
    }
    if (improveNotice?.key === key) {
      setImproveNotice(null)
    }
    if (stepNotice?.key === key) {
      setStepNotice(null)
    }
    scheduleAutosave()
  }

  function moveStep(index: number, delta: number) {
    const target = index + delta
    const next = [...stepsRef.current]
    if (target < 0 || target >= next.length) {
      return
    }
    const [moved] = next.splice(index, 1)
    next.splice(target, 0, moved)
    editVersionRef.current += 1
    applySteps(next)
    scheduleAutosave()
  }

  function updateDescription(key: string, description: string) {
    editVersionRef.current += 1
    applySteps(stepsRef.current.map((step) => (step.key === key ? { ...step, description } : step)))
    scheduleAutosave()
  }

  async function improveDescription(step: DraftStep) {
    if (improvingKey !== null || !step.description.trim()) {
      return
    }
    setImprovingKey(step.key)
    setImprovePreview(null)
    setImproveNotice(null)
    try {
      const result = await sceneApi.improveStep(songId, step.description)
      if (!mountedRef.current) {
        return
      }
      if (!result.description.trim()) {
        setImproveNotice({ key: step.key, message: 'ИИ не вернул описание. Попробуйте ещё раз.' })
        return
      }
      setImprovePreview({ key: step.key, original: step.description, improved: result.description })
    } catch (err) {
      if (!mountedRef.current) {
        return
      }
      setImproveNotice({ key: step.key, message: improveErrorMessage(err) })
    } finally {
      if (mountedRef.current) {
        setImprovingKey(null)
      }
    }
  }

  function applyImprovement(preview: ImprovePreview) {
    if (!stepsRef.current.some((step) => step.key === preview.key)) {
      setImprovePreview(null)
      return
    }
    updateDescription(preview.key, preview.improved)
    setImprovePreview(null)
  }

  /** Переносит из ответа сервера block_text шагов, не затирая локальные описания. */
  function applySavedScene(scene: Scene) {
    const savedById = new Map(scene.steps.map((step) => [step.id, step]))
    applySteps(
      stepsRef.current.map((step) => {
        if (step.id === null) {
          return step
        }
        const saved = savedById.get(step.id)
        if (!saved) {
          return step
        }
        return { ...step, blockText: saved.block_text }
      })
    )
  }

  function sceneOrReferenceError(err: unknown, onMessage: (message: string) => void): boolean {
    if (err instanceof ApiError && err.status === 409 && isReferenceFolderErrorCode(err.code)) {
      onReferencesRequired(err.code)
      return true
    }
    const sceneError = readSceneError(err)
    if (sceneError) {
      setShowEmptyHighlights(true)
      onMessage(sceneBlockerMessage(sceneError))
      return true
    }
    return false
  }

  async function handleGenerate(mode: SceneGenerateMode) {
    if (generatingRef.current) {
      return
    }
    if (!isComplete) {
      setShowEmptyHighlights(true)
      return
    }
    const confirmed =
      mode !== 'all' ||
      !hasBlocks ||
      window.confirm('Сгенерировать текст заново? Готовые блоки будут заменены.')
    if (!confirmed) {
      return
    }
    generatingRef.current = true
    setPendingGenerate(true)
    setGenerateError(null)
    setStepNotice(null)
    try {
      const saved = await flushSave()
      if (!saved) {
        setGenerateError('Не удалось сохранить сцену. Проверьте соединение и попробуйте ещё раз.')
        return
      }
      const result = await sceneApi.generate(songId, mode)
      if (!mountedRef.current) {
        return
      }
      applySavedScene(result.scene)
      setRequired(result.scene.required)
      if (result.lyrics) {
        onLyricsChange(result.lyrics)
      }
      if (result.failed_step_id !== null) {
        setResumeAvailable(true)
        setGenerateError(
          result.error ?? 'ИИ не смог написать блок. Готовые блоки сохранены — можно продолжить генерацию.'
        )
      } else {
        setResumeAvailable(false)
      }
    } catch (err) {
      if (!mountedRef.current) {
        return
      }
      if (!sceneOrReferenceError(err, setGenerateError)) {
        setGenerateError(errorMessage(err))
      }
    } finally {
      generatingRef.current = false
      if (mountedRef.current) {
        setPendingGenerate(false)
      }
    }
  }

  async function regenerateBlock(step: DraftStep) {
    if (step.id === null || regeneratingKey !== null || pendingGenerate) {
      return
    }
    const stepId = step.id
    setRegeneratingKey(step.key)
    setStepNotice(null)
    try {
      const saved = await flushSave()
      if (!saved) {
        setStepNotice({ key: step.key, message: 'Не удалось сохранить сцену. Попробуйте ещё раз.' })
        return
      }
      const result = await sceneApi.regenerateStep(songId, stepId)
      if (!mountedRef.current) {
        return
      }
      applySavedScene(result.scene)
      if (result.lyrics) {
        onLyricsChange(result.lyrics)
      }
    } catch (err) {
      if (!mountedRef.current) {
        return
      }
      const handled = sceneOrReferenceError(err, (message) => setStepNotice({ key: step.key, message }))
      if (!handled) {
        setStepNotice({
          key: step.key,
          message:
            err instanceof ApiError && err.status === 502
              ? 'ИИ не смог перегенерировать блок. Старый текст остался без изменений.'
              : errorMessage(err),
        })
      }
    } finally {
      if (mountedRef.current) {
        setRegeneratingKey(null)
      }
    }
  }

  return (
    <Card>
      <CardHeader>
        <CardTitle>Сцена трека</CardTitle>
        <CardDescription>
          Опишите, о чём каждый блок. ИИ напишет текст по шагам сцены и сохранит цельную историю; порядок и
          повторы шагов задаёте вы.
        </CardDescription>
      </CardHeader>
      <CardContent className="flex flex-col gap-4">
        <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-muted-foreground">
          <span role="status" aria-live="polite">
            {saveState === 'saving' && 'Сохранение...'}
            {saveState === 'saved' && 'Сохранено'}
            {saveState === 'error' && <span className="text-destructive">Ошибка сохранения</span>}
          </span>
          <span>
            Шагов: {steps.length} из {SCENE_MAX_STEPS}
          </span>
        </div>
        {saveError && (
          <p role="alert" className="text-sm text-destructive">
            {saveError}
          </p>
        )}
        {loading && <p className="text-sm text-muted-foreground">Загрузка сцены...</p>}
        {loadError && (
          <p role="alert" className="text-sm text-destructive">
            {loadError}
          </p>
        )}
        {!loading && !loadError && steps.length === 0 && hasLyrics && (
          <div className="rounded-md border border-dashed p-3 text-sm text-muted-foreground">
            Заполните сцену, чтобы сгенерировать текст. Старый текст песни остаётся на месте, пока вы не
            запустите генерацию.
          </div>
        )}

        {steps.length > 0 && (
          <div className="flex flex-col gap-3">
            {steps.map((step, index) => {
              const empty = !step.description.trim()
              const highlighted = empty && showEmptyHighlights
              const improving = improvingKey === step.key
              const preview = improvePreview?.key === step.key ? improvePreview : null
              const blockText = step.blockText && step.blockText.trim() ? step.blockText : null
              return (
                <div
                  key={step.key}
                  className={cn('flex flex-col gap-2 rounded-md border p-3', highlighted && 'border-destructive')}
                >
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <span className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">
                      Шаг {index + 1} · {sceneStepTag(step.type)}
                    </span>
                    <div className="flex flex-wrap items-center gap-1">
                      <Button
                        variant="ghost"
                        size="icon-xs"
                        aria-label={`Поднять шаг ${index + 1}`}
                        disabled={index === 0 || pendingGenerate}
                        onClick={() => moveStep(index, -1)}
                      >
                        <ArrowUp className="size-3.5" />
                      </Button>
                      <Button
                        variant="ghost"
                        size="icon-xs"
                        aria-label={`Опустить шаг ${index + 1}`}
                        disabled={index === steps.length - 1 || pendingGenerate}
                        onClick={() => moveStep(index, 1)}
                      >
                        <ArrowDown className="size-3.5" />
                      </Button>
                      <Button
                        variant="ghost"
                        size="icon-xs"
                        aria-label={`Удалить шаг ${index + 1}`}
                        disabled={pendingGenerate}
                        onClick={() => removeStep(step.key)}
                      >
                        <Trash2 className="size-3.5" />
                      </Button>
                      <Button
                        variant="outline"
                        size="sm"
                        className="gap-1"
                        title="Улучшить через ИИ"
                        aria-label={`Улучшить через ИИ описание шага ${index + 1}`}
                        disabled={empty || improving || improvingKey !== null || pendingGenerate}
                        onClick={() => void improveDescription(step)}
                      >
                        {improving ? <Loader2 className="size-3.5 animate-spin" /> : <Wand2 className="size-3.5" />}
                        Улучшить через ИИ
                      </Button>
                    </div>
                  </div>
                  <Textarea
                    aria-label={`Описание шага ${index + 1}`}
                    aria-invalid={highlighted}
                    value={step.description}
                    maxLength={SCENE_DESCRIPTION_MAX}
                    className="min-h-20"
                    placeholder="Например: герой возвращается в город, где всё осталось как раньше"
                    onChange={(event) => updateDescription(step.key, event.target.value)}
                  />
                  <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-muted-foreground">
                    <span className={highlighted ? 'text-destructive' : undefined}>
                      {highlighted && 'Опишите этот шаг'}
                    </span>
                    <span>
                      {step.description.length} / {SCENE_DESCRIPTION_MAX}
                    </span>
                  </div>
                  {preview && (
                    <div className="flex flex-col gap-2 rounded-md border p-3">
                      <div className="flex flex-col gap-1 text-sm">
                        <span className="text-xs font-medium text-muted-foreground">Было</span>
                        <p className="whitespace-pre-wrap">{preview.original}</p>
                      </div>
                      <div className="flex flex-col gap-1 text-sm">
                        <span className="text-xs font-medium text-muted-foreground">Стало</span>
                        <p className="whitespace-pre-wrap">{preview.improved}</p>
                      </div>
                      <div className="flex flex-wrap gap-2">
                        <Button size="sm" onClick={() => applyImprovement(preview)}>
                          Применить
                        </Button>
                        <Button variant="ghost" size="sm" onClick={() => setImprovePreview(null)}>
                          Отклонить
                        </Button>
                      </div>
                    </div>
                  )}
                  {improveNotice?.key === step.key && (
                    <p role="alert" className="text-sm text-destructive">
                      {improveNotice.message}
                    </p>
                  )}
                  {blockText && (
                    <div className="flex flex-col gap-2 rounded-md bg-muted/60 p-3">
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <span className="text-xs font-medium text-muted-foreground">
                          Готовый блок {sceneStepTag(step.type)}
                        </span>
                        <Button
                          variant="outline"
                          size="sm"
                          disabled={regeneratingKey !== null || pendingGenerate}
                          onClick={() => void regenerateBlock(step)}
                        >
                          {regeneratingKey === step.key ? 'Перегенерация...' : 'Перегенерировать блок'}
                        </Button>
                      </div>
                      <p className="whitespace-pre-wrap text-sm">{blockText}</p>
                    </div>
                  )}
                  {stepNotice?.key === step.key && (
                    <p role="alert" className="text-sm text-destructive">
                      {stepNotice.message}
                    </p>
                  )}
                </div>
              )
            })}
          </div>
        )}

        {!loading && !loadError && (
          <>
            <div className="flex flex-col gap-2">
              <p className="text-xs font-medium text-muted-foreground">Добавить шаг</p>
              <div className="flex flex-wrap gap-2">
                {SCENE_STEP_TYPES.map((type) => (
                  <Button
                    key={type}
                    variant="outline"
                    size="sm"
                    className="gap-1"
                    aria-label={`Добавить шаг ${sceneStepTag(type)}`}
                    disabled={!canAddStep}
                    onClick={() => addStep(type)}
                  >
                    <Plus className="size-3.5" />
                    {sceneStepTag(type)}
                  </Button>
                ))}
              </div>
              {!canAddStep && (
                <p className="text-xs text-muted-foreground">В сцене не больше {SCENE_MAX_STEPS} шагов.</p>
              )}
            </div>

            <div className="flex flex-col gap-2 rounded-md border p-3">
              <div className="flex flex-wrap items-center gap-2">
                <div
                  className={cn('inline-flex', !canGenerate && 'cursor-not-allowed')}
                  onClick={() => {
                    if (!canGenerate) {
                      setShowEmptyHighlights(true)
                    }
                  }}
                >
                  <Button
                    className="gap-2"
                    aria-describedby={canGenerate ? undefined : reasonId}
                    disabled={!canGenerate || pendingGenerate || regeneratingKey !== null}
                    onClick={() => void handleGenerate('all')}
                  >
                    {pendingGenerate ? (
                      <Loader2 className="size-4 animate-spin" />
                    ) : (
                      <Sparkles className="size-4" />
                    )}
                    {hasBlocks ? 'Сгенерировать заново' : 'Сгенерировать текст'}
                  </Button>
                </div>
                {resumeAvailable && (
                  <Button
                    variant="outline"
                    disabled={pendingGenerate || regeneratingKey !== null}
                    onClick={() => void handleGenerate('resume')}
                  >
                    Продолжить генерацию
                  </Button>
                )}
              </div>
              {!canGenerate && (
                <div id={reasonId} className="flex flex-col gap-1 text-xs text-muted-foreground">
                  {steps.length === 0 ? (
                    <p>Создайте сцену: добавьте хотя бы один шаг.</p>
                  ) : (
                    <p>Опишите каждый шаг сцены перед генерацией:</p>
                  )}
                  {missingLabels.length > 0 && (
                    <ul className="list-disc pl-4">
                      {missingLabels.map((label) => (
                        <li key={label}>{label}</li>
                      ))}
                    </ul>
                  )}
                </div>
              )}
              {pendingGenerate && (
                <p role="status" className="text-sm text-muted-foreground">
                  Пишем блоки по порядку сцены...
                </p>
              )}
              {generateError && (
                <p role="alert" className="text-sm text-destructive">
                  {generateError}
                </p>
              )}
            </div>
          </>
        )}
      </CardContent>
    </Card>
  )
}
