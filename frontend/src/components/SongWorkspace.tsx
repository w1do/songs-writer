import { ApiError, referenceFoldersApi, songsApi } from '@/api'
import { useEffect, useRef, useState } from 'react'
import { ExportDialog } from '@/components/ExportDialog'
import { ReferencesRequiredDialog } from '@/components/ReferencesRequiredDialog'
import { SceneBuilder } from '@/components/SceneBuilder'
import { SongChat } from '@/components/SongChat'
import { type CopyItem, SongCopyButtons } from '@/components/SongCopyButtons'
import { SongLyricsPanel } from '@/components/SongLyricsPanel'
import { ReferenceUpload } from '@/components/ReferenceUpload'
import { StoryPanel } from '@/components/StoryPanel'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { Select } from '@/components/ui/select'
import { parseLyricsSections, sectionKey } from '@/lib/lyrics'
import { isReferenceFolderErrorCode, type ReferenceFolderErrorCode } from '@/lib/reference'
import type { SceneState } from '@/lib/scene'
import type { Preset, ReferenceFolder, Song } from '@/types'

interface SongWorkspaceProps {
  song: Song
  presets: Preset[]
}

const COPY_LIMIT = 1000

function buildStyleText(preset: Preset | null, song: Song): string {
  if (!preset) {
    return song.track_settings?.style_prompt ?? ''
  }
  const bpm =
    preset.bpm_min != null && preset.bpm_max != null
      ? `${preset.bpm_min}-${preset.bpm_max}`
      : String(preset.bpm_min ?? preset.bpm_max ?? '')
  const parts: [string, string | null | undefined][] = [
    ['Genre', preset.genre],
    ['BPM', bpm],
    ['Energy', preset.energy == null ? '' : String(preset.energy)],
    ['Style', preset.style_prompt],
    ['Sound scene', preset.sound_scene],
    ['Hooks', preset.hooks_prompt],
    ['Effects', preset.effects_prompt],
    ['Chorus vocal style', preset.chorus_vocal_style],
    ['Description', preset.description],
  ]
  return parts
    .filter(([, value]) => value && value.trim())
    .map(([label, value]) => `${label}: ${value}`)
    .join('\n')
    .slice(0, COPY_LIMIT)
}

export function SongWorkspace({ song, presets }: SongWorkspaceProps) {
  const [story, setStory] = useState(song.story)
  const [lyrics, setLyrics] = useState(song.lyrics ?? '')
  const [changedKeys, setChangedKeys] = useState<Set<string>>(() => new Set())
  const [exportOpen, setExportOpen] = useState(false)

  const [presetId, setPresetId] = useState(song.preset_id ?? '')
  const preset = presets.find((item) => item.id === presetId) ?? null

  const [folders, setFolders] = useState<ReferenceFolder[]>([])
  const [foldersError, setFoldersError] = useState<string | null>(null)
  const [referenceFolderId, setReferenceFolderId] = useState(
    song.reference_folder_id === null || song.reference_folder_id === undefined
      ? ''
      : String(song.reference_folder_id)
  )
  const [referencesDialog, setReferencesDialog] = useState<ReferenceFolderErrorCode | null>(null)
  const [sceneState, setSceneState] = useState<SceneState>({ required: false, isComplete: false })
  const folderSelectRef = useRef<HTMLSelectElement>(null)

  useEffect(() => {
    let active = true
    referenceFoldersApi.list().then(
      (list) => {
        if (active) {
          setFolders(list)
        }
      },
      (err: unknown) => {
        if (active) {
          setFoldersError(err instanceof Error ? err.message : 'Не удалось загрузить папки референсов')
        }
      }
    )
    return () => {
      active = false
    }
  }, [])

  async function handlePresetChange(next: string) {
    const previous = presetId
    setPresetId(next)
    try {
      await songsApi.update(song.id, { preset_id: next || null })
    } catch {
      setPresetId(previous)
    }
  }

  async function handleReferenceFolderChange(next: string) {
    const folder = folders.find((item) => String(item.id) === next)
    if (!folder) {
      return
    }
    if (folder.texts_count === 0) {
      setReferencesDialog('reference_folder_empty')
      return
    }
    const previous = referenceFolderId
    setReferenceFolderId(next)
    try {
      await songsApi.update(song.id, { reference_folder_id: folder.id })
    } catch (err) {
      setReferenceFolderId(previous)
      if (err instanceof ApiError && err.status === 409 && isReferenceFolderErrorCode(err.code)) {
        setReferencesDialog(err.code)
      }
    }
  }

  const referenceFolderName =
    folders.find((item) => String(item.id) === referenceFolderId)?.name ?? song.reference_folder_name ?? null

  const hasLyrics = lyrics.trim().length > 0

  const copyItems: CopyItem[] = [
    { label: 'Копировать текст песни', value: lyrics },
    { label: 'Копировать style-подсказку', value: buildStyleText(preset, song).slice(0, COPY_LIMIT) },
    {
      label: 'Копировать negative-подсказку',
      value: (
        preset?.negative_style_prompt || song.track_settings?.negative_style_prompt || ''
      ).slice(0, COPY_LIMIT),
    },
  ]

  function handleLyricsChange(next: string) {
    const previous = new Set(parseLyricsSections(lyrics).map(sectionKey))
    setChangedKeys(
      new Set(
        parseLyricsSections(next)
          .map(sectionKey)
          .filter((key) => !previous.has(key))
      )
    )
    setLyrics(next)
  }

  return (
    <div className="grid w-full gap-6">
      <Card size="sm">
        <CardHeader>
          <CardTitle>{song.title || 'Песня без названия'}</CardTitle>
          <CardDescription>
            Пресет: {preset ? `${preset.name} (${preset.genre})` : 'не выбран'} · Референсы:{' '}
            {referenceFolderName ?? 'не выбраны'}
          </CardDescription>
        </CardHeader>
        <CardContent className="flex flex-col gap-2">
          <label className="flex flex-col gap-1.5 text-sm font-medium">
            Папка референсов
            <Select
              ref={folderSelectRef}
              value={referenceFolderId}
              disabled={folders.length === 0}
              onChange={(event) => void handleReferenceFolderChange(event.target.value)}
            >
              <option value="" disabled>
                {folders.length === 0 ? 'Нет папок референсов' : 'Выберите папку'}
              </option>
              {folders.map((folder) => (
                <option key={folder.id} value={folder.id}>
                  {folder.name} · {folder.texts_count > 0 ? `${folder.texts_count} текстов` : 'нет текстов'}
                </option>
              ))}
            </Select>
          </label>
          {foldersError && (
            <p role="alert" className="text-sm text-destructive">
              {foldersError}
            </p>
          )}
          {!referenceFolderId && !foldersError && (
            <p className="text-xs text-muted-foreground">
              Без папки референсов генерация текста недоступна.
            </p>
          )}
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle>Референс песни</CardTitle>
          <CardDescription>
            Загрузите песню, которая нравится: ИИ определит мотив, подачу и стиль и создаст пресет.
          </CardDescription>
        </CardHeader>
        <CardContent>
          <ReferenceUpload />
        </CardContent>
      </Card>

      <StoryPanel songId={song.id} story={story} onSaved={setStory} />

      <SceneBuilder
        songId={song.id}
        hasLyrics={hasLyrics}
        onLyricsChange={handleLyricsChange}
        onReferencesRequired={setReferencesDialog}
        onSceneStateChange={setSceneState}
      />

      <Card>
        <CardHeader>
          <CardTitle>Текст песни</CardTitle>
          <CardDescription>
            Текст создаёт ИИ по истории и вашим просьбам в чате. Строку можно выбрать и поправить точечно, не
            перегенерируя весь текст.
          </CardDescription>
        </CardHeader>
        <CardContent className="flex flex-col gap-4">
          {hasLyrics ? (
            <SongLyricsPanel
              key={`${song.id}-${lyrics}`}
              songId={song.id}
              lyrics={lyrics}
              changedKeys={changedKeys}
              onLyricsChange={handleLyricsChange}
              onReferencesRequired={setReferencesDialog}
            />
          ) : (
            <p className="text-sm text-muted-foreground">
              Расскажите историю и напишите в чат, с чего начать.
            </p>
          )}
          <div className="flex flex-wrap items-center justify-between gap-2">
            <SongCopyButtons items={copyItems} />
            <Button variant="outline" size="sm" onClick={() => setExportOpen(true)}>
              Export
            </Button>
          </div>
        </CardContent>
      </Card>

      <SongChat
        songId={song.id}
        presetId={presetId}
        sceneLocked={sceneState.required && !sceneState.isComplete}
        onPresetChange={(id) => void handlePresetChange(id)}
        onLyricsChange={handleLyricsChange}
        onReferencesRequired={setReferencesDialog}
      />

      {exportOpen && <ExportDialog songId={song.id} onClose={() => setExportOpen(false)} />}

      {referencesDialog && (
        <ReferencesRequiredDialog
          code={referencesDialog}
          onGoToReferences={() => {
            setReferencesDialog(null)
            window.location.hash = '#/references'
          }}
          onSelectFolder={() => {
            setReferencesDialog(null)
            folderSelectRef.current?.focus()
          }}
          onClose={() => setReferencesDialog(null)}
        />
      )}
    </div>
  )
}
