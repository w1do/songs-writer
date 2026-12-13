import { ApiError, request } from './client'
import type {
  ChatMessage,
  ContinueSectionResult,
  LineActionInput,
  LineActionResult,
  LyricsDraftResult,
  Preset,
  PresetInput,
  ReferenceFolder,
  ReferenceText,
  ReferenceTextDetail,
  ReferenceTextInput,
  ReferenceTextUpdateInput,
  ReferenceUploadResult,
  Rule,
  RuleCategory,
  RuleInput,
  Scene,
  SceneGenerateMode,
  SceneGenerateResult,
  SceneImproveResult,
  SceneRegenerateResult,
  SceneStepInput,
  Song,
  SongChatResponse,
  SongCreateInput,
  SongExport,
  SongListItem,
  SongReference,
  SongUpdateInput,
} from '@/types'

export { ApiError, setUnauthorizedHandler } from './client'

export const authApi = {
  login: (email: string, password: string) => request<void>('POST', '/auth/login', { email, password }),
  logout: () => request<void>('POST', '/auth/logout'),
}

export const presetsApi = {
  list: () => request<Preset[]>('GET', '/presets'),
  get: (id: string) => request<Preset>('GET', `/presets/${id}`),
  create: (body: PresetInput) => request<Preset>('POST', '/presets', body),
  update: (id: string, body: Partial<PresetInput>) => request<Preset>('PATCH', `/presets/${id}`, body),
  remove: (id: string) => request<void>('DELETE', `/presets/${id}`),
  generate: (prompt: string) => request<Preset>('POST', '/presets/generate', { prompt }),
}

export const songsApi = {
  list: () => request<SongListItem[]>('GET', '/songs'),
  create: (body: SongCreateInput) => request<Song>('POST', '/songs', body),
  remove: (id: string) => request<void>('DELETE', `/songs/${id}`),
  get: (id: string) => request<Song>('GET', `/songs/${id}`),
  update: (id: string, body: SongUpdateInput) => request<Song>('PATCH', `/songs/${id}`, body),
  exportData: (id: string) => request<SongExport>('GET', `/songs/${id}/export`),
}

export const referencesApi = {
  upload: (file: File) => {
    const body = new FormData()
    body.append('file', file)
    return request<SongReference>('POST', '/songs/reference', body)
  },
}

export const referenceFoldersApi = {
  list: () => request<ReferenceFolder[]>('GET', '/reference-folders'),
  create: (name: string) => request<ReferenceFolder>('POST', '/reference-folders', { name }),
  update: (id: number, name: string) => request<ReferenceFolder>('PATCH', `/reference-folders/${id}`, { name }),
  remove: (id: number) => request<void>('DELETE', `/reference-folders/${id}`),
  reindex: (id: number) => request<ReferenceFolder>('POST', `/reference-folders/${id}/reindex`),
}

function isUploadResult(value: unknown): value is ReferenceUploadResult {
  if (!value || typeof value !== 'object') {
    return false
  }
  const data = value as { items?: unknown; errors?: unknown }
  return Array.isArray(data.items) && Array.isArray(data.errors)
}

export const referenceTextsApi = {
  list: (folderId: number) => request<ReferenceText[]>('GET', `/reference-folders/${folderId}/texts`),
  get: (id: number) => request<ReferenceTextDetail>('GET', `/reference-texts/${id}`),
  create: (folderId: number, body: ReferenceTextInput) =>
    request<ReferenceTextDetail>('POST', `/reference-folders/${folderId}/texts`, body),
  upload: async (folderId: number, files: File[], title?: string) => {
    const body = new FormData()
    for (const file of files) {
      body.append('files', file)
    }
    if (title?.trim()) {
      body.append('title', title.trim())
    }
    try {
      return await request<ReferenceUploadResult>('POST', `/reference-folders/${folderId}/texts/upload`, body)
    } catch (err) {
      // Неподдерживаемые файлы возвращаются с 422 и списком ошибок без detail.
      if (err instanceof ApiError && err.status === 422 && isUploadResult(err.data)) {
        return err.data
      }
      throw err
    }
  },
  update: (id: number, body: ReferenceTextUpdateInput) =>
    request<ReferenceTextDetail>('PATCH', `/reference-texts/${id}`, body),
  remove: (id: number) => request<void>('DELETE', `/reference-texts/${id}`),
}

export const rulesApi = {
  listCategories: () => request<RuleCategory[]>('GET', '/rules/categories'),
  list: () => request<Rule[]>('GET', '/rules'),
  create: (body: RuleInput) => request<Rule>('POST', '/rules', body),
  update: (id: number, body: Partial<RuleInput>) => request<Rule>('PATCH', `/rules/${id}`, body),
  remove: (id: number) => request<void>('DELETE', `/rules/${id}`),
}

export const sceneApi = {
  get: (songId: string) => request<Scene>('GET', `/songs/${songId}/scene`),
  save: (songId: string, steps: SceneStepInput[]) => request<Scene>('PUT', `/songs/${songId}/scene`, { steps }),
  improveStep: (songId: string, description: string) =>
    request<SceneImproveResult>('POST', `/songs/${songId}/scene/improve-step`, { description }),
  generate: (songId: string, mode: SceneGenerateMode) =>
    request<SceneGenerateResult>('POST', `/songs/${songId}/scene/generate`, { mode }),
  regenerateStep: (songId: string, stepId: number) =>
    request<SceneRegenerateResult>('POST', `/songs/${songId}/scene/steps/${stepId}/regenerate`),
}

export const aiApi = {
  listMessages: (songId: string) => request<ChatMessage[]>('GET', `/songs/${songId}/messages`),
  chat: (songId: string, message: string) =>
    request<SongChatResponse>('POST', `/songs/${songId}/chat`, { message }),
  draftLyrics: (songId: string, presetId: string | null) =>
    request<LyricsDraftResult>('POST', `/songs/${songId}/draft-lyrics`, { preset_id: presetId }),
  lineAction: (songId: string, body: LineActionInput) =>
    request<LineActionResult>('POST', `/songs/${songId}/line-action`, body),
  continueSection: (songId: string, section: string) =>
    request<ContinueSectionResult>('POST', `/songs/${songId}/continue-section`, { section }),
}
