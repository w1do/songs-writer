import { useEffect, useRef, useState, type FormEvent } from 'react'
import { ApiError, referenceFoldersApi, songsApi } from '@/api'
import { ReferencesRequiredDialog } from '@/components/ReferencesRequiredDialog'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { Input } from '@/components/ui/input'
import { Select } from '@/components/ui/select'
import { Textarea } from '@/components/ui/textarea'
import { isReferenceFolderErrorCode, type ReferenceFolderErrorCode } from '@/lib/reference'
import type { Preset, ReferenceFolder, Song } from '@/types'

interface SongCreateFormProps {
  presets: Preset[]
  onCreated: (song: Song) => void
}

export function SongCreateForm({ presets, onCreated }: SongCreateFormProps) {
  const [idea, setIdea] = useState('')
  const [title, setTitle] = useState('')
  const [presetId, setPresetId] = useState('')
  const [folders, setFolders] = useState<ReferenceFolder[]>([])
  const [folderId, setFolderId] = useState('')
  const [foldersLoading, setFoldersLoading] = useState(true)
  const [foldersError, setFoldersError] = useState<string | null>(null)
  const [referencesDialog, setReferencesDialog] = useState<ReferenceFolderErrorCode | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [pending, setPending] = useState(false)
  const folderSelectRef = useRef<HTMLSelectElement>(null)

  useEffect(() => {
    let active = true
    referenceFoldersApi.list().then(
      (list) => {
        if (active) {
          setFolders(list)
          setFoldersLoading(false)
        }
      },
      (err: unknown) => {
        if (active) {
          setFoldersError(err instanceof Error ? err.message : 'Не удалось загрузить папки референсов')
          setFoldersLoading(false)
        }
      }
    )
    return () => {
      active = false
    }
  }, [])

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const trimmedIdea = idea.trim()
    if (!trimmedIdea) {
      return
    }
    const selectedFolder = folders.find((folder) => String(folder.id) === folderId) ?? null
    if (foldersError) {
      setError(foldersError)
      return
    }
    if (folders.length === 0) {
      setReferencesDialog('reference_folder_required')
      return
    }
    if (!selectedFolder) {
      setError('Выберите папку референсов')
      return
    }
    if (selectedFolder.texts_count === 0) {
      setReferencesDialog('reference_folder_empty')
      return
    }
    setPending(true)
    setError(null)
    try {
      const song = await songsApi.create({
        idea: trimmedIdea,
        title: title.trim() || null,
        preset_id: presetId || null,
        reference_folder_id: selectedFolder.id,
      })
      window.location.hash = `#/songs/${song.id}`
      onCreated(song)
    } catch (err) {
      if (err instanceof ApiError && err.status === 409 && isReferenceFolderErrorCode(err.code)) {
        setReferencesDialog(err.code)
      } else {
        setError(err instanceof Error ? err.message : 'Не удалось создать песню')
      }
      setPending(false)
    }
  }

  return (
    <Card className="mx-auto w-full max-w-xl">
      <CardHeader>
        <CardTitle>Новая песня</CardTitle>
      </CardHeader>
      <CardContent>
        <form className="flex flex-col gap-4" onSubmit={handleSubmit}>
          <label className="flex flex-col gap-1.5 text-sm font-medium">
            Идея песни
            <Textarea
              required
              rows={4}
              placeholder="О чём будет песня"
              value={idea}
              onChange={(event) => setIdea(event.target.value)}
            />
          </label>
          <label className="flex flex-col gap-1.5 text-sm font-medium">
            Название (необязательно)
            <Input value={title} onChange={(event) => setTitle(event.target.value)} />
          </label>
          <label className="flex flex-col gap-1.5 text-sm font-medium">
            Пресет жанра
            <Select value={presetId} onChange={(event) => setPresetId(event.target.value)}>
              <option value="">Без пресета</option>
              {presets.map((preset) => (
                <option key={preset.id} value={preset.id}>
                  {preset.name} · {preset.genre}
                </option>
              ))}
            </Select>
          </label>
          <label className="flex flex-col gap-1.5 text-sm font-medium">
            Папка референсов
            <Select
              ref={folderSelectRef}
              aria-required="true"
              value={folderId}
              disabled={foldersLoading}
              onChange={(event) => {
                setFolderId(event.target.value)
                setError(null)
              }}
            >
              <option value="">{foldersLoading ? 'Загрузка папок...' : 'Выберите папку'}</option>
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
          {!foldersLoading && !foldersError && folders.length === 0 && (
            <p className="text-sm text-muted-foreground">
              Папок референсов пока нет. Создайте папку и загрузите в неё тексты.
            </p>
          )}
          {error && (
            <p role="alert" className="text-sm text-destructive">
              {error}
            </p>
          )}
          <Button type="submit" disabled={pending || foldersLoading || !idea.trim()}>
            {pending ? 'Создание...' : 'Создать песню'}
          </Button>
        </form>
      </CardContent>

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
    </Card>
  )
}
