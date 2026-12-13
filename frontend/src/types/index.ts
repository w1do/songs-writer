export type UUID = string

export interface Preset {
  id: UUID
  name: string
  genre: string
  bpm_min: number | null
  bpm_max: number | null
  energy: number | null
  rhyme_scheme: string | null
  syllables_min: number | null
  syllables_max: number | null
  style_prompt: string | null
  negative_style_prompt: string | null
  sound_scene: string | null
  hooks_prompt: string | null
  effects_prompt: string | null
  chorus_vocal_style: string | null
  description: string | null
  created_at: string
  updated_at: string
}

export interface PresetInput {
  name: string
  genre: string
  bpm_min?: number | null
  bpm_max?: number | null
  energy?: number | null
  rhyme_scheme?: string | null
  syllables_min?: number | null
  syllables_max?: number | null
  style_prompt?: string | null
  negative_style_prompt?: string | null
  sound_scene?: string | null
  hooks_prompt?: string | null
  effects_prompt?: string | null
  chorus_vocal_style?: string | null
  description?: string | null
}

export interface TrackSettings {
  style_prompt?: string | null
  negative_style_prompt?: string | null
  performance?: string | null
}

export type GenerationSettings = Record<string, unknown>

export interface Song {
  id: UUID
  title: string | null
  story: string | null
  idea: string | null
  lyrics: string | null
  track_settings: TrackSettings | null
  analysis: Record<string, unknown> | null
  generation_settings: GenerationSettings | null
  preset_id: UUID | null
  reference_folder_id: number | null
  reference_folder_name: string | null
  kind: string
  analysis_status: ReferenceAnalysisStatus | null
  created_at: string
  updated_at: string
}

export interface SongListItem {
  id: UUID
  title: string | null
  idea: string
  preset_id: UUID | null
  created_at: string
  updated_at: string
}

export interface SongCreateInput {
  idea: string
  title?: string | null
  preset_id?: UUID | null
  reference_folder_id: number
}

export interface SongUpdateInput {
  title?: string | null
  idea?: string | null
  story?: string | null
  lyrics?: string | null
  track_settings?: TrackSettings | null
  analysis?: Record<string, unknown> | null
  generation_settings?: GenerationSettings | null
  preset_id?: UUID | null
  reference_folder_id?: number | null
}

export interface SongExport {
  song_id: UUID
  title: string | null
  lyrics: string | null
  style_prompt: string | null
  negative_style_prompt: string | null
  performance: string | null
  generation_settings: GenerationSettings | null
}

export interface ChatMessage {
  id: UUID
  role: 'user' | 'assistant'
  content: string
  created_at: string
}

export interface SongChatResponse {
  reply: string
  lyrics: string | null
  messages: ChatMessage[]
  reference_warnings?: string[] | null
  reference_notice?: string | null
}

export type ReferenceAnalysisStatus = 'pending' | 'done' | 'failed'

export interface SongReference {
  id: UUID
  title: string | null
  kind: string
  analysis_status: ReferenceAnalysisStatus | null
}

export interface LyricsDraftInput {
  preset_id: UUID | null
}

export interface LyricsDraftResult {
  variants: string[]
  reference_warnings?: string[] | null
  reference_notice?: string | null
}

export type LineAction = 'variants' | 'continue' | 'rewrite' | 'rhyme' | 'flow' | 'vocal'

export interface LineActionInput {
  action: LineAction
  line: string
  selection?: string | null
}

export interface LineActionResult {
  variants: string[]
  note?: string | null
  reference_warnings?: string[] | null
  reference_notice?: string | null
  quality_warnings?: string[] | null
}

export interface ContinueSectionResult {
  variants: string[]
  note?: string | null
  reference_warnings?: string[] | null
  reference_notice?: string | null
  quality_warnings?: string[] | null
}

export type ReferenceFolderIndexStatus = 'idle' | 'indexing' | 'indexed' | 'error'

export interface ReferenceFolder {
  id: number
  name: string
  texts_count: number
  songs_count: number
  index_status: ReferenceFolderIndexStatus
  index_error: string | null
  indexed_at: string | null
  created_at: string
}

export type ReferenceTextIndexStatus = 'pending' | 'indexed' | 'error'

export interface ReferenceSyllableStats {
  mean: number
  min: number
  max: number
}

export interface ReferenceRhymeProfile {
  dominant_scheme: string
  schemes: Record<string, number>
  rhymed_line_share: number
  multi_syllable_share: number
  internal_rhyme_share: number
  examples: string[][]
}

export interface ReferenceLexiconProfile {
  top_words: string[]
  unique_ratio: number
}

export interface ReferenceStyleProfile {
  version: number
  sections: number
  lines: number
  avg_lines_per_section: number
  syllables: ReferenceSyllableStats
  rhyme: ReferenceRhymeProfile
  lexicon: ReferenceLexiconProfile
  summary: string
}

export interface ReferenceText {
  id: number
  folder_id: number
  title: string | null
  source: 'paste' | 'file'
  filename: string | null
  preview: string
  chars_count: number
  index_status: ReferenceTextIndexStatus
  index_error: string | null
  chunks_count: number
  style_profile?: ReferenceStyleProfile | null
  created_at: string
  updated_at: string
}

export interface ReferenceTextDetail extends ReferenceText {
  text: string
}

export interface ReferenceTextInput {
  title?: string
  text: string
}

export interface ReferenceTextUpdateInput {
  title?: string
  text?: string
}

export type ReferenceUploadErrorCode = 'unsupported_format' | 'empty_file' | 'too_large' | 'parse_error'

export interface ReferenceUploadError {
  filename: string
  code: ReferenceUploadErrorCode
  message: string
}

export interface ReferenceUploadResult {
  items: ReferenceTextDetail[]
  errors: ReferenceUploadError[]
}

export interface RuleCategory {
  key: string
  label: string
}

export interface Rule {
  id: number
  category: string
  title: string
  text: string
  source: string | null
  is_active: boolean
  is_default: boolean
  position: number
}

export interface RuleInput {
  category: string
  title: string
  text: string
  is_active?: boolean
  position?: number
}

export type SceneStepType = 'Intro' | 'Verse' | 'Hook' | 'Chorus' | 'Bridge' | 'Outro'

export interface SceneStep {
  id: number
  position: number
  type: SceneStepType
  description: string
  block_text: string | null
}

export interface SceneIncompleteStep {
  id: number
  position: number
  type: SceneStepType
}

export interface Scene {
  song_id: UUID
  required: boolean
  steps: SceneStep[]
  is_complete: boolean
  incomplete_steps: SceneIncompleteStep[]
  has_blocks: boolean
}

export interface SceneStepInput {
  id?: number
  type: SceneStepType
  description: string
}

export type SceneGenerateMode = 'all' | 'resume'

export interface SceneGenerateResult {
  scene: Scene
  lyrics: string
  generated_step_ids: number[]
  failed_step_id: number | null
  error: string | null
}

export interface SceneRegenerateResult {
  scene: Scene
  lyrics: string
}

export interface SceneImproveResult {
  description: string
}
