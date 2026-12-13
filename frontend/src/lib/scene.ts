import { ApiError } from '@/api'
import type { SceneIncompleteStep, SceneStepType } from '@/types'

export const SCENE_STEP_TYPES: SceneStepType[] = ['Intro', 'Verse', 'Hook', 'Chorus', 'Bridge', 'Outro']

export const SCENE_MAX_STEPS = 30

export const SCENE_DESCRIPTION_MAX = 2000

export type SceneErrorCode = 'scene_required' | 'scene_incomplete'

export interface SceneErrorInfo {
  code: SceneErrorCode
  message: string
  incompleteSteps: SceneIncompleteStep[]
}

/** Состояние сцены, от которого зависит блокировка старого «Черновика текста» в чате. */
export interface SceneState {
  /** Серверный флаг обязательности сцены: scene.required. */
  required: boolean
  /** Сцена создана и все описания заполнены. */
  isComplete: boolean
}

export function sceneStepTag(type: SceneStepType): string {
  return `[${type}]`
}

export function sceneStepTitle(position: number, type: SceneStepType): string {
  return `Шаг ${position} — ${sceneStepTag(type)}`
}

export function isSceneStepType(value: unknown): value is SceneStepType {
  return typeof value === 'string' && SCENE_STEP_TYPES.some((type) => type === value)
}

export function isSceneErrorCode(code: string | null | undefined): code is SceneErrorCode {
  return code === 'scene_required' || code === 'scene_incomplete'
}

function readIncompleteSteps(data: unknown): SceneIncompleteStep[] {
  const detail = data && typeof data === 'object' ? (data as { detail?: unknown }).detail : null
  const raw = detail && typeof detail === 'object' ? (detail as { incomplete_steps?: unknown }).incomplete_steps : null
  if (!Array.isArray(raw)) {
    return []
  }
  return raw.flatMap((item) => {
    if (!item || typeof item !== 'object') {
      return []
    }
    const step = item as { id?: unknown; position?: unknown; type?: unknown }
    if (typeof step.id !== 'number' || typeof step.position !== 'number' || !isSceneStepType(step.type)) {
      return []
    }
    return [{ id: step.id, position: step.position, type: step.type }]
  })
}

/** Разбор 409 scene_required / scene_incomplete из ответа сервера. */
export function readSceneError(err: unknown): SceneErrorInfo | null {
  if (!(err instanceof ApiError) || err.status !== 409 || !isSceneErrorCode(err.code)) {
    return null
  }
  return { code: err.code, message: err.message, incompleteSteps: readIncompleteSteps(err.data) }
}

/** Сообщение с перечнем незаполненных шагов из ответа сервера. */
export function sceneBlockerMessage(info: SceneErrorInfo): string {
  if (info.incompleteSteps.length === 0) {
    return info.message
  }
  const list = info.incompleteSteps.map((step) => sceneStepTitle(step.position, step.type)).join(', ')
  return `${info.message} Незаполненные шаги: ${list}.`
}
