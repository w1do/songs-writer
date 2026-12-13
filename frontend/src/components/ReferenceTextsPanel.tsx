import { useEffect, useState, type DragEvent, type FormEvent } from 'react'
import { Pencil, Trash2, X } from 'lucide-react'
import { referenceTextsApi } from '@/api'
import { ReferenceIndexBadge } from '@/components/ReferenceIndexBadge'
import { ReferenceStyleProfileCard } from '@/components/ReferenceStyleProfileCard'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Textarea } from '@/components/ui/textarea'
import { REFERENCE_TEXT_EXTENSIONS, validateReferenceTextFile } from '@/lib/reference'
import { cn } from '@/lib/utils'
import type { ReferenceFolder, ReferenceStyleProfile, ReferenceText, ReferenceUploadError } from '@/types'

interface ReferenceTextsPanelProps {
  folder: ReferenceFolder
  reloadKey: number
  onChanged: () => Promise<void> | void
}

type AddMode = 'paste' | 'files'

interface EditState {
  id: number
  title: string
  text: string
  styleProfile: ReferenceStyleProfile | null
}

function errorMessage(err: unknown): string {
  return err instanceof Error ? err.message : 'Не удалось выполнить действие'
}

export function ReferenceTextsPanel({ folder, reloadKey, onChanged }: ReferenceTextsPanelProps) {
  const [texts, setTexts] = useState<ReferenceText[]>([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [message, setMessage] = useState<string | null>(null)
  const [localKey, setLocalKey] = useState(0)

  const [mode, setMode] = useState<AddMode>('paste')
  const [pasteTitle, setPasteTitle] = useState('')
  const [pasteText, setPasteText] = useState('')
  const [pastePending, setPastePending] = useState(false)

  const [files, setFiles] = useState<File[]>([])
  const [fileTitle, setFileTitle] = useState('')
  const [uploadPending, setUploadPending] = useState(false)
  const [uploadErrors, setUploadErrors] = useState<ReferenceUploadError[]>([])
  const [dragging, setDragging] = useState(false)

  const [editing, setEditing] = useState<EditState | null>(null)
  const [editLoading, setEditLoading] = useState<number | null>(null)
  const [editPending, setEditPending] = useState(false)

  useEffect(() => {
    let active = true
    referenceTextsApi.list(folder.id).then(
      (list) => {
        if (active) {
          setTexts(list)
          setError(null)
          setLoading(false)
        }
      },
      (err: unknown) => {
        if (active) {
          setError(errorMessage(err))
          setLoading(false)
        }
      }
    )
    return () => {
      active = false
    }
  }, [folder.id, reloadKey, localKey])

  function reloadTexts() {
    setLocalKey((key) => key + 1)
  }

  function resetEditing() {
    setEditing(null)
  }

  async function handlePaste(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const text = pasteText.trim()
    if (!text) {
      return
    }
    setPastePending(true)
    setError(null)
    setMessage(null)
    try {
      const created = await referenceTextsApi.create(folder.id, {
        text,
        title: pasteTitle.trim() || undefined,
      })
      setPasteTitle('')
      setPasteText('')
      reloadTexts()
      await onChanged()
      setMessage(
        created.index_status === 'error'
          ? `Текст добавлен, но индексация не удалась: ${created.index_error ?? 'неизвестная ошибка'}`
          : 'Текст добавлен и проиндексирован'
      )
    } catch (err) {
      setError(errorMessage(err))
    } finally {
      setPastePending(false)
    }
  }

  function addFiles(selected: FileList | null) {
    if (!selected || selected.length === 0) {
      return
    }
    setFiles(Array.from(selected))
    setUploadErrors([])
    setMessage(null)
  }

  function handleDrop(event: DragEvent<HTMLDivElement>) {
    event.preventDefault()
    setDragging(false)
    addFiles(event.dataTransfer.files)
  }

  function removeFile(index: number) {
    setFiles((current) => current.filter((_, itemIndex) => itemIndex !== index))
  }

  async function handleUpload() {
    if (files.length === 0 || uploadPending) {
      return
    }
    setUploadPending(true)
    setError(null)
    setMessage(null)
    const localErrors: ReferenceUploadError[] = []
    const validFiles: File[] = []
    for (const file of files) {
      const problem = validateReferenceTextFile(file)
      if (problem) {
        localErrors.push({ filename: file.name, code: problem.code, message: problem.message })
      } else {
        validFiles.push(file)
      }
    }
    if (validFiles.length === 0) {
      setUploadErrors(localErrors)
      setUploadPending(false)
      return
    }
    try {
      const result = await referenceTextsApi.upload(
        folder.id,
        validFiles,
        files.length === 1 ? fileTitle : undefined
      )
      setUploadErrors([...localErrors, ...result.errors])
      setFiles([])
      setFileTitle('')
      reloadTexts()
      await onChanged()
      setMessage(
        result.items.length > 0
          ? `Загружено файлов: ${result.items.length}`
          : 'Ни один файл не загружен'
      )
    } catch (err) {
      setError(errorMessage(err))
    } finally {
      setUploadPending(false)
    }
  }

  async function startEdit(item: ReferenceText) {
    setEditLoading(item.id)
    setError(null)
    setMessage(null)
    try {
      const detail = await referenceTextsApi.get(item.id)
      setEditing({
        id: detail.id,
        title: detail.title ?? '',
        text: detail.text,
        styleProfile: detail.style_profile ?? null,
      })
    } catch (err) {
      setError(errorMessage(err))
    } finally {
      setEditLoading(null)
    }
  }

  async function handleSaveEdit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!editing || !editing.text.trim() || editPending) {
      return
    }
    setEditPending(true)
    setError(null)
    setMessage(null)
    try {
      const updated = await referenceTextsApi.update(editing.id, {
        title: editing.title.trim() || undefined,
        text: editing.text,
      })
      setEditing(null)
      reloadTexts()
      await onChanged()
      setMessage(
        updated.index_status === 'error'
          ? `Текст сохранён, но индексация не удалась: ${updated.index_error ?? 'неизвестная ошибка'}`
          : 'Текст сохранён и переиндексирован'
      )
    } catch (err) {
      setError(errorMessage(err))
    } finally {
      setEditPending(false)
    }
  }

  async function handleDelete(item: ReferenceText) {
    const label = item.title || item.filename || 'без названия'
    if (!window.confirm(`Удалить текст «${label}»?`)) {
      return
    }
    setError(null)
    setMessage(null)
    try {
      await referenceTextsApi.remove(item.id)
      if (editing?.id === item.id) {
        resetEditing()
      }
      reloadTexts()
      await onChanged()
      setMessage('Текст удалён')
    } catch (err) {
      setError(errorMessage(err))
    }
  }

  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div>
          <h3 className="text-sm font-semibold">Тексты папки «{folder.name}»</h3>
          <p className="text-xs text-muted-foreground">
            {folder.texts_count} текстов · привязано песен: {folder.songs_count}
          </p>
        </div>
        <ReferenceIndexBadge status={folder.index_status} />
      </div>

      {folder.index_status === 'indexing' && (
        <p role="status" className="text-sm text-muted-foreground">
          Идёт переиндексация папки. Статус обновится автоматически.
        </p>
      )}
      {folder.index_status === 'error' && (
        <p role="alert" className="text-sm text-destructive">
          Не удалось переиндексировать папку: {folder.index_error ?? 'неизвестная ошибка'}. Индексация
          не завершена, поиск работает по уже построенному индексу, если он был.
        </p>
      )}

      <div className="flex flex-col gap-3 rounded-lg border p-3">
        <div className="flex gap-1">
          <Button variant={mode === 'paste' ? 'secondary' : 'ghost'} size="sm" onClick={() => setMode('paste')}>
            Вставить текст
          </Button>
          <Button variant={mode === 'files' ? 'secondary' : 'ghost'} size="sm" onClick={() => setMode('files')}>
            Загрузить файлы
          </Button>
        </div>

        {mode === 'paste' ? (
          <form className="flex flex-col gap-2" onSubmit={handlePaste}>
            <Input
              aria-label="Название текста"
              placeholder="Название (необязательно)"
              value={pasteTitle}
              onChange={(event) => setPasteTitle(event.target.value)}
            />
            <Textarea
              required
              rows={6}
              aria-label="Текст референса"
              placeholder="Вставьте текст песни или его фрагмент"
              value={pasteText}
              onChange={(event) => setPasteText(event.target.value)}
            />
            <div className="flex justify-end">
              <Button type="submit" disabled={pastePending || !pasteText.trim()}>
                {pastePending ? 'Сохранение...' : 'Сохранить текст'}
              </Button>
            </div>
          </form>
        ) : (
          <div className="flex flex-col gap-2">
            <div
              className={cn(
                'flex flex-col gap-2 rounded-md border border-dashed p-3',
                dragging && 'border-primary bg-primary/5'
              )}
              onDragOver={(event) => {
                event.preventDefault()
                setDragging(true)
              }}
              onDragLeave={() => setDragging(false)}
              onDrop={handleDrop}
            >
              <Input
                type="file"
                multiple
                accept={REFERENCE_TEXT_EXTENSIONS.join(',')}
                aria-label="Файлы референсов"
                onChange={(event) => {
                  addFiles(event.target.files)
                  event.target.value = ''
                }}
              />
              <p className="text-xs text-muted-foreground">
                Поддерживаются TXT, MD, DOCX, PDF, RTF. Файлы можно перетащить в это поле.
              </p>
              {files.length > 0 && (
                <ul className="flex flex-col gap-1">
                  {files.map((file, index) => (
                    <li key={`${file.name}-${index}`} className="flex items-center justify-between gap-2 text-sm">
                      <span className="truncate">{file.name}</span>
                      <Button
                        type="button"
                        variant="ghost"
                        size="icon-xs"
                        aria-label={`Убрать файл ${file.name}`}
                        onClick={() => removeFile(index)}
                      >
                        <X className="size-3" />
                      </Button>
                    </li>
                  ))}
                </ul>
              )}
            </div>
            {files.length === 1 && (
              <Input
                aria-label="Название загружаемого текста"
                placeholder="Название (необязательно)"
                value={fileTitle}
                onChange={(event) => setFileTitle(event.target.value)}
              />
            )}
            <div className="flex justify-end">
              <Button disabled={uploadPending || files.length === 0} onClick={() => void handleUpload()}>
                {uploadPending ? 'Загрузка...' : 'Загрузить'}
              </Button>
            </div>
          </div>
        )}

        {uploadErrors.length > 0 && (
          <ul className="flex flex-col gap-1 text-sm text-destructive">
            {uploadErrors.map((item, index) => (
              <li key={`${item.filename}-${index}`}>
                <span className="font-medium">{item.filename}</span>: {item.message}
              </li>
            ))}
          </ul>
        )}
      </div>

      {message && (
        <p role="status" className="text-sm text-muted-foreground">
          {message}
        </p>
      )}
      {error && (
        <p role="alert" className="text-sm text-destructive">
          {error}
        </p>
      )}

      {loading && <p className="text-sm text-muted-foreground">Загрузка текстов...</p>}
      {!loading && texts.length === 0 && (
        <p className="text-sm text-muted-foreground">В папке пока нет текстов. Добавьте первый.</p>
      )}
      {!loading && texts.length > 0 && (
        <ul className="flex flex-col gap-2">
          {texts.map((item) => (
            <li key={item.id} className="flex flex-col gap-2 rounded-lg border p-3">
              <div className="flex flex-wrap items-start justify-between gap-2">
                <div className="min-w-0">
                  <p className="truncate text-sm font-medium">{item.title || item.filename || 'Без названия'}</p>
                  <p className="text-xs text-muted-foreground">
                    {item.source === 'file' ? 'Файл' : 'Вставка'} · {item.chars_count} знаков ·{' '}
                    {item.chunks_count} фрагментов
                    {item.filename && item.title ? ` · ${item.filename}` : ''}
                  </p>
                </div>
                <div className="flex flex-wrap items-center gap-2">
                  <ReferenceIndexBadge status={item.index_status} />
                  <Button
                    variant="outline"
                    size="sm"
                    className="gap-1"
                    disabled={editLoading === item.id}
                    onClick={() => void startEdit(item)}
                  >
                    <Pencil className="size-3.5" />
                    {editLoading === item.id ? 'Загрузка...' : 'Изменить'}
                  </Button>
                  <Button
                    variant="ghost"
                    size="sm"
                    className="gap-1 text-destructive hover:text-destructive"
                    onClick={() => void handleDelete(item)}
                  >
                    <Trash2 className="size-3.5" />
                    Удалить
                  </Button>
                </div>
              </div>
              {item.preview && <p className="line-clamp-2 text-sm text-muted-foreground">{item.preview}</p>}
              {item.index_status === 'error' && (
                <p className="text-xs text-destructive">
                  {item.index_error ?? 'Не удалось проиндексировать текст'}
                </p>
              )}
              {editing?.id === item.id && (
                <>
                  <form className="flex flex-col gap-2 rounded-md border p-2" onSubmit={handleSaveEdit}>
                    <Input
                      aria-label="Название текста"
                      placeholder="Название"
                      value={editing.title}
                      onChange={(event) => setEditing({ ...editing, title: event.target.value })}
                    />
                    <Textarea
                      required
                      rows={8}
                      aria-label="Текст референса"
                      value={editing.text}
                      onChange={(event) => setEditing({ ...editing, text: event.target.value })}
                    />
                    <div className="flex justify-end gap-2">
                      <Button type="button" variant="ghost" size="sm" onClick={resetEditing}>
                        Отмена
                      </Button>
                      <Button type="submit" size="sm" disabled={editPending || !editing.text.trim()}>
                        {editPending ? 'Сохранение...' : 'Сохранить'}
                      </Button>
                    </div>
                  </form>
                  <ReferenceStyleProfileCard profile={editing.styleProfile} />
                </>
              )}
            </li>
          ))}
        </ul>
      )}
    </div>
  )
}
