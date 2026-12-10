import { useCallback, useEffect, useRef, useState, type FormEvent } from 'react'
import { FolderOpen, Pencil, Plus, RefreshCw, Trash2 } from 'lucide-react'
import { referenceFoldersApi } from '@/api'
import { ReferenceIndexBadge } from '@/components/ReferenceIndexBadge'
import { ReferenceTextsPanel } from '@/components/ReferenceTextsPanel'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { cn } from '@/lib/utils'
import type { ReferenceFolder } from '@/types'

const POLL_INTERVAL_MS = 2000

function errorMessage(err: unknown): string {
  return err instanceof Error ? err.message : 'Не удалось выполнить действие'
}

export function ReferencesManager() {
  const [folders, setFolders] = useState<ReferenceFolder[]>([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)
  const [selectedId, setSelectedId] = useState<number | null>(null)
  const [newName, setNewName] = useState('')
  const [creating, setCreating] = useState(false)
  const [renameId, setRenameId] = useState<number | null>(null)
  const [renameName, setRenameName] = useState('')
  const [busyId, setBusyId] = useState<number | null>(null)
  const [reindexPending, setReindexPending] = useState<number | null>(null)
  const [textsReloadKey, setTextsReloadKey] = useState(0)
  const indexingIdsRef = useRef<Set<number>>(new Set())

  const refreshFolders = useCallback(async () => {
    try {
      setFolders(await referenceFoldersApi.list())
    } catch (err) {
      setError(errorMessage(err))
    }
  }, [])

  useEffect(() => {
    let active = true
    referenceFoldersApi.list().then(
      (list) => {
        if (active) {
          setFolders(list)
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
  }, [])

  const hasIndexing = folders.some((folder) => folder.index_status === 'indexing')

  useEffect(() => {
    if (!hasIndexing) {
      return
    }
    indexingIdsRef.current = new Set(
      folders.filter((folder) => folder.index_status === 'indexing').map((folder) => folder.id)
    )
    const timer = setInterval(() => {
      referenceFoldersApi.list().then(
        (list) => {
          setFolders(list)
          const stillIndexing = new Set(
            list.filter((folder) => folder.index_status === 'indexing').map((folder) => folder.id)
          )
          const completed = Array.from(indexingIdsRef.current).filter((id) => !stillIndexing.has(id))
          indexingIdsRef.current = stillIndexing
          if (completed.length === 0) {
            return
          }
          setTextsReloadKey((key) => key + 1)
          const failed = list.find(
            (folder) => completed.includes(folder.id) && folder.index_status === 'error'
          )
          if (failed) {
            setError(
              `Не удалось переиндексировать папку: ${failed.index_error ?? 'неизвестная ошибка'}. Индексация не завершена, поиск работает по уже построенному индексу, если он был.`
            )
          } else {
            setNotice('Индексация папки завершена')
          }
        },
        () => undefined
      )
    }, POLL_INTERVAL_MS)
    return () => clearInterval(timer)
  }, [hasIndexing, folders])

  const selected = folders.find((folder) => folder.id === selectedId) ?? null

  async function handleCreate(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const name = newName.trim()
    if (!name || creating) {
      return
    }
    setCreating(true)
    setError(null)
    setNotice(null)
    try {
      const folder = await referenceFoldersApi.create(name)
      setFolders((current) => [...current, folder])
      setNewName('')
      setSelectedId(folder.id)
      setNotice(`Папка «${folder.name}» создана`)
    } catch (err) {
      setError(errorMessage(err))
    } finally {
      setCreating(false)
    }
  }

  function startRename(folder: ReferenceFolder) {
    setRenameId(folder.id)
    setRenameName(folder.name)
    setError(null)
  }

  async function handleRename(event: FormEvent<HTMLFormElement>, folder: ReferenceFolder) {
    event.preventDefault()
    const name = renameName.trim()
    if (!name || busyId !== null) {
      return
    }
    setBusyId(folder.id)
    setError(null)
    setNotice(null)
    try {
      const updated = await referenceFoldersApi.update(folder.id, name)
      setFolders((current) => current.map((item) => (item.id === updated.id ? updated : item)))
      setRenameId(null)
      setNotice(`Папка переименована в «${updated.name}»`)
    } catch (err) {
      setError(errorMessage(err))
    } finally {
      setBusyId(null)
    }
  }

  async function handleDelete(folder: ReferenceFolder) {
    const warning =
      folder.songs_count > 0
        ? ` Песен, привязанных к папке: ${folder.songs_count} — они останутся без референсов.`
        : ' Привязанных песен нет.'
    if (
      !window.confirm(
        `Удалить папку «${folder.name}»? Текстов в папке: ${folder.texts_count}.${warning} Действие необратимо.`
      )
    ) {
      return
    }
    setError(null)
    setNotice(null)
    try {
      await referenceFoldersApi.remove(folder.id)
      setFolders((current) => current.filter((item) => item.id !== folder.id))
      if (selectedId === folder.id) {
        setSelectedId(null)
      }
      setNotice(`Папка «${folder.name}» удалена`)
    } catch (err) {
      setError(errorMessage(err))
    }
  }

  async function handleReindex(folder: ReferenceFolder) {
    if (reindexPending !== null) {
      return
    }
    setReindexPending(folder.id)
    setError(null)
    setNotice(null)
    try {
      const updated = await referenceFoldersApi.reindex(folder.id)
      setFolders((current) => current.map((item) => (item.id === updated.id ? updated : item)))
      setNotice(`Переиндексация папки «${folder.name}» запущена`)
    } catch (err) {
      setError(errorMessage(err))
    } finally {
      setReindexPending(null)
    }
  }

  return (
    <div className="flex w-full flex-col gap-4">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h2 className="text-base font-semibold">Референсы</h2>
          <p className="text-sm text-muted-foreground">
            Папки с текстами, на которые ИИ ориентируется по рифме и подаче. Строки референсов не копируются.
          </p>
        </div>
      </div>

      <form className="flex flex-col gap-2 sm:flex-row" onSubmit={handleCreate}>
        <Input
          aria-label="Название новой папки"
          placeholder="Название папки, например RAP"
          value={newName}
          onChange={(event) => setNewName(event.target.value)}
        />
        <Button type="submit" className="gap-1" disabled={creating || !newName.trim()}>
          <Plus className="size-4" />
          {creating ? 'Создание...' : 'Создать папку'}
        </Button>
      </form>

      {notice && (
        <p role="status" className="text-sm text-muted-foreground">
          {notice}
        </p>
      )}
      {error && (
        <p role="alert" className="text-sm text-destructive">
          {error}
        </p>
      )}

      {loading && <p className="text-sm text-muted-foreground">Загрузка папок...</p>}

      {!loading && folders.length === 0 && (
        <div className="flex flex-col items-center gap-3 rounded-xl border border-dashed p-8 text-center">
          <span className="flex size-12 items-center justify-center rounded-full bg-primary/10 text-primary">
            <FolderOpen className="size-6" />
          </span>
          <p className="text-sm text-muted-foreground">
            Папок пока нет. Создайте папку и добавьте в неё тексты, которые нравятся.
          </p>
        </div>
      )}

      {!loading && folders.length > 0 && (
        <div className="grid gap-4 lg:grid-cols-[320px_1fr]">
          <ul className="flex flex-col gap-2">
            {folders.map((folder) => (
              <li
                key={folder.id}
                className={cn(
                  'flex flex-col gap-2 rounded-xl border bg-card p-3',
                  selectedId === folder.id && 'border-primary bg-primary/5'
                )}
              >
                {renameId === folder.id ? (
                  <form className="flex flex-col gap-2" onSubmit={(event) => void handleRename(event, folder)}>
                    <Input
                      aria-label="Новое название папки"
                      value={renameName}
                      onChange={(event) => setRenameName(event.target.value)}
                    />
                    <div className="flex justify-end gap-2">
                      <Button type="button" variant="ghost" size="sm" onClick={() => setRenameId(null)}>
                        Отмена
                      </Button>
                      <Button type="submit" size="sm" disabled={busyId !== null || !renameName.trim()}>
                        Сохранить
                      </Button>
                    </div>
                  </form>
                ) : (
                  <>
                    <button
                      type="button"
                      className="flex items-start gap-2 text-left"
                      onClick={() => setSelectedId(folder.id)}
                    >
                      <span className="flex size-9 shrink-0 items-center justify-center rounded-md bg-primary/10 text-primary">
                        <FolderOpen className="size-4" />
                      </span>
                      <span className="min-w-0 flex-1">
                        <span className="block truncate font-medium">{folder.name}</span>
                        <span className="mt-0.5 block text-xs text-muted-foreground">
                          {folder.texts_count} текстов · привязано песен: {folder.songs_count}
                        </span>
                      </span>
                    </button>
                    <div className="flex items-center justify-between gap-2">
                      <ReferenceIndexBadge status={folder.index_status} />
                      <div className="flex gap-1">
                        <Button
                          variant="ghost"
                          size="icon-sm"
                          aria-label={`Переименовать папку ${folder.name}`}
                          title="Переименовать"
                          onClick={() => startRename(folder)}
                        >
                          <Pencil className="size-3.5" />
                        </Button>
                        <Button
                          variant="ghost"
                          size="icon-sm"
                          aria-label={`Удалить папку ${folder.name}`}
                          title="Удалить"
                          className="text-destructive hover:text-destructive"
                          onClick={() => void handleDelete(folder)}
                        >
                          <Trash2 className="size-3.5" />
                        </Button>
                      </div>
                    </div>
                    {folder.index_status === 'error' && (
                      <p className="text-xs text-destructive">
                        {folder.index_error ?? 'Ошибка индексации'}. Индексация не завершена, поиск
                        работает по уже построенному индексу, если он был.
                      </p>
                    )}
                    <Button
                      variant="outline"
                      size="sm"
                      className="gap-1"
                      disabled={folder.index_status === 'indexing' || reindexPending === folder.id}
                      onClick={() => void handleReindex(folder)}
                    >
                      <RefreshCw
                        className={
                          folder.index_status === 'indexing' ? 'size-3.5 animate-spin' : 'size-3.5'
                        }
                      />
                      {folder.index_status === 'indexing' ? 'Индексация...' : 'Обновить'}
                    </Button>
                  </>
                )}
              </li>
            ))}
          </ul>

          <div className="rounded-xl border p-3">
            {selected ? (
              <ReferenceTextsPanel
                key={selected.id}
                folder={selected}
                reloadKey={textsReloadKey}
                onChanged={refreshFolders}
              />
            ) : (
              <p className="text-sm text-muted-foreground">Выберите папку, чтобы посмотреть тексты.</p>
            )}
          </div>
        </div>
      )}
    </div>
  )
}
