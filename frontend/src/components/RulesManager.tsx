import { useEffect, useState, type FormEvent } from 'react'
import { BookOpenCheck, Pencil, Plus, Trash2 } from 'lucide-react'
import { rulesApi } from '@/api'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Select } from '@/components/ui/select'
import { Textarea } from '@/components/ui/textarea'
import type { Rule, RuleCategory, RuleInput } from '@/types'

interface RuleDraft {
  category: string
  title: string
  text: string
}

const EMPTY_DRAFT: RuleDraft = { category: '', title: '', text: '' }

const CATEGORY_LABELS: Record<string, string> = {
  banned_words: 'Запрещённые слова (жёсткий список)',
}

const CATEGORY_HINTS: Record<string, string> = {
  banned_words:
    'Слова и выражения через запятую или с новой строки. AI не будет их использовать, а готовый текст проверяется по этому списку.',
}

function errorMessage(err: unknown): string {
  return err instanceof Error ? err.message : 'Не удалось выполнить действие'
}

export function RulesManager() {
  const [categories, setCategories] = useState<RuleCategory[]>([])
  const [rules, setRules] = useState<Rule[]>([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)

  const [addingCategory, setAddingCategory] = useState<string | null>(null)
  const [addDraft, setAddDraft] = useState<RuleDraft>(EMPTY_DRAFT)
  const [addPending, setAddPending] = useState(false)

  const [editingId, setEditingId] = useState<number | null>(null)
  const [editDraft, setEditDraft] = useState<RuleDraft>(EMPTY_DRAFT)
  const [editPending, setEditPending] = useState(false)
  const [busyId, setBusyId] = useState<number | null>(null)

  useEffect(() => {
    let active = true
    Promise.all([rulesApi.listCategories(), rulesApi.list()]).then(
      ([categoryList, ruleList]) => {
        if (active) {
          setCategories(categoryList)
          setRules(ruleList)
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

  const groups: { key: string; label: string; rules: Rule[] }[] = categories.map((category) => ({
    key: category.key,
    label: category.label,
    rules: rules
      .filter((rule) => rule.category === category.key)
      .sort((left, right) => left.position - right.position),
  }))
  const knownKeys = new Set(categories.map((category) => category.key))
  for (const rule of rules) {
    if (!knownKeys.has(rule.category)) {
      knownKeys.add(rule.category)
      groups.push({
        key: rule.category,
        label: CATEGORY_LABELS[rule.category] ?? rule.category,
        rules: rules.filter((item) => item.category === rule.category),
      })
    }
  }

  function startAdd(category: string) {
    setAddingCategory(category)
    setAddDraft({ ...EMPTY_DRAFT, category })
    setEditingId(null)
    setError(null)
  }

  function startEdit(rule: Rule) {
    setEditingId(rule.id)
    setEditDraft({ category: rule.category, title: rule.title, text: rule.text })
    setAddingCategory(null)
    setError(null)
  }

  async function handleAdd(event: FormEvent<HTMLFormElement>, category: string) {
    event.preventDefault()
    if (!addDraft.title.trim() || !addDraft.text.trim() || addPending) {
      return
    }
    setAddPending(true)
    setError(null)
    setNotice(null)
    try {
      const input: RuleInput = {
        category,
        title: addDraft.title.trim(),
        text: addDraft.text.trim(),
      }
      const created = await rulesApi.create(input)
      setRules((current) => [...current, created])
      setAddDraft(EMPTY_DRAFT)
      setAddingCategory(null)
      setNotice('Правило добавлено')
    } catch (err) {
      setError(errorMessage(err))
    } finally {
      setAddPending(false)
    }
  }

  async function handleSaveEdit(event: FormEvent<HTMLFormElement>, rule: Rule) {
    event.preventDefault()
    if (!editDraft.title.trim() || !editDraft.text.trim() || editPending) {
      return
    }
    setEditPending(true)
    setError(null)
    setNotice(null)
    try {
      const updated = await rulesApi.update(rule.id, {
        category: editDraft.category,
        title: editDraft.title.trim(),
        text: editDraft.text.trim(),
      })
      setRules((current) => current.map((item) => (item.id === updated.id ? updated : item)))
      setEditingId(null)
      setNotice('Правило сохранено')
    } catch (err) {
      setError(errorMessage(err))
    } finally {
      setEditPending(false)
    }
  }

  async function toggleActive(rule: Rule) {
    if (busyId === rule.id) {
      return
    }
    setBusyId(rule.id)
    setError(null)
    setNotice(null)
    try {
      const updated = await rulesApi.update(rule.id, { is_active: !rule.is_active })
      setRules((current) => current.map((item) => (item.id === updated.id ? updated : item)))
    } catch (err) {
      setError(errorMessage(err))
    } finally {
      setBusyId(null)
    }
  }

  async function handleDelete(rule: Rule) {
    if (!window.confirm(`Удалить правило «${rule.title}»?`)) {
      return
    }
    setError(null)
    setNotice(null)
    try {
      await rulesApi.remove(rule.id)
      setRules((current) => current.filter((item) => item.id !== rule.id))
      if (editingId === rule.id) {
        setEditingId(null)
      }
      setNotice('Правило удалено')
    } catch (err) {
      setError(errorMessage(err))
    }
  }

  return (
    <div className="flex w-full flex-col gap-4">
      <div>
        <h2 className="text-base font-semibold">Правила</h2>
        <p className="text-sm text-muted-foreground">
          Правила применяются ко всем песням автоматически. Выключенные правила не попадают в промпт.
        </p>
      </div>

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
      {loading && <p className="text-sm text-muted-foreground">Загрузка правил...</p>}

      {!loading &&
        groups.map((group) => (
          <section key={group.key} className="flex flex-col gap-3 rounded-xl border p-4">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex items-center gap-2">
                <span className="flex size-8 items-center justify-center rounded-md bg-primary/10 text-primary">
                  <BookOpenCheck className="size-4" />
                </span>
                <h3 className="text-sm font-semibold">{group.label}</h3>
                <span className="text-xs text-muted-foreground">{group.rules.length}</span>
              </div>
              <Button variant="outline" size="sm" className="gap-1" onClick={() => startAdd(group.key)}>
                <Plus className="size-3.5" />
                Добавить правило
              </Button>
            </div>

            {group.rules.length === 0 && (
              <p className="text-sm text-muted-foreground">В этой категории пока нет правил.</p>
            )}

            <ul className="flex flex-col gap-2">
              {group.rules.map((rule) => (
                <li key={rule.id} className="flex flex-col gap-2 rounded-lg border p-3">
                  <div className="flex flex-wrap items-start justify-between gap-2">
                    <div className="min-w-0">
                      <p className="flex flex-wrap items-center gap-2 text-sm font-medium">
                        {rule.title}
                        {rule.is_default && (
                          <span className="rounded-full bg-muted px-2 py-0.5 text-xs font-normal text-muted-foreground">
                            стартовое
                          </span>
                        )}
                        <span
                          className={
                            rule.is_active
                              ? 'rounded-full bg-emerald-500/10 px-2 py-0.5 text-xs font-normal text-emerald-700 dark:text-emerald-400'
                              : 'rounded-full bg-muted px-2 py-0.5 text-xs font-normal text-muted-foreground'
                          }
                        >
                          {rule.is_active ? 'активно' : 'выключено'}
                        </span>
                      </p>
                      <p className="mt-1 whitespace-pre-wrap text-sm text-muted-foreground">{rule.text}</p>
                      {rule.source && <p className="mt-1 text-xs text-muted-foreground">Источник: {rule.source}</p>}
                    </div>
                    <div className="flex flex-wrap items-center gap-2">
                      <label className="flex items-center gap-2 text-sm">
                        <input
                          type="checkbox"
                          className="size-4 accent-primary"
                          checked={rule.is_active}
                          disabled={busyId === rule.id}
                          onChange={() => void toggleActive(rule)}
                        />
                        Активно
                      </label>
                      <Button variant="outline" size="sm" className="gap-1" onClick={() => startEdit(rule)}>
                        <Pencil className="size-3.5" />
                        Изменить
                      </Button>
                      <Button
                        variant="ghost"
                        size="sm"
                        className="gap-1 text-destructive hover:text-destructive"
                        onClick={() => void handleDelete(rule)}
                      >
                        <Trash2 className="size-3.5" />
                        Удалить
                      </Button>
                    </div>
                  </div>

                  {editingId === rule.id && (
                    <form className="flex flex-col gap-2 rounded-md border p-2" onSubmit={(event) => void handleSaveEdit(event, rule)}>
                      <Select
                        aria-label="Категория правила"
                        value={editDraft.category}
                        onChange={(event) => setEditDraft({ ...editDraft, category: event.target.value })}
                      >
                        {categories.map((category) => (
                          <option key={category.key} value={category.key}>
                            {category.label}
                          </option>
                        ))}
                        {!categories.some((category) => category.key === editDraft.category) && (
                          <option value={editDraft.category}>
                            {CATEGORY_LABELS[editDraft.category] ?? editDraft.category}
                          </option>
                        )}
                      </Select>
                      <Input
                        aria-label="Заголовок правила"
                        value={editDraft.title}
                        onChange={(event) => setEditDraft({ ...editDraft, title: event.target.value })}
                      />
                      <Textarea
                        required
                        rows={4}
                        aria-label="Текст правила"
                        value={editDraft.text}
                        onChange={(event) => setEditDraft({ ...editDraft, text: event.target.value })}
                      />
                      {CATEGORY_HINTS[editDraft.category] && (
                        <p className="text-xs text-muted-foreground">{CATEGORY_HINTS[editDraft.category]}</p>
                      )}
                      <div className="flex justify-end gap-2">
                        <Button type="button" variant="ghost" size="sm" onClick={() => setEditingId(null)}>
                          Отмена
                        </Button>
                        <Button
                          type="submit"
                          size="sm"
                          disabled={editPending || !editDraft.title.trim() || !editDraft.text.trim()}
                        >
                          {editPending ? 'Сохранение...' : 'Сохранить'}
                        </Button>
                      </div>
                    </form>
                  )}
                </li>
              ))}
            </ul>

            {addingCategory === group.key && (
              <form
                className="flex flex-col gap-2 rounded-md border p-2"
                onSubmit={(event) => void handleAdd(event, group.key)}
              >
                <Input
                  aria-label="Заголовок нового правила"
                  placeholder="Заголовок правила"
                  value={addDraft.title}
                  onChange={(event) => setAddDraft({ ...addDraft, title: event.target.value })}
                />
                <Textarea
                  required
                  rows={4}
                  aria-label="Текст нового правила"
                  placeholder="Что должно или не должно быть в тексте"
                  value={addDraft.text}
                  onChange={(event) => setAddDraft({ ...addDraft, text: event.target.value })}
                />
                {CATEGORY_HINTS[group.key] && (
                  <p className="text-xs text-muted-foreground">{CATEGORY_HINTS[group.key]}</p>
                )}
                <div className="flex justify-end gap-2">
                  <Button type="button" variant="ghost" size="sm" onClick={() => setAddingCategory(null)}>
                    Отмена
                  </Button>
                  <Button
                    type="submit"
                    size="sm"
                    disabled={addPending || !addDraft.title.trim() || !addDraft.text.trim()}
                  >
                    {addPending ? 'Сохранение...' : 'Добавить'}
                  </Button>
                </div>
              </form>
            )}
          </section>
        ))}
    </div>
  )
}
