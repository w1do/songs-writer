export interface LyricsSection {
  label: string | null
  body: string
}

const SECTION_TAG = /^\s*\[([^\]\n]+)\]\s*$/

export function parseLyricsSections(lyrics: string): LyricsSection[] {
  const sections: LyricsSection[] = []
  let label: string | null = null
  let lines: string[] = []

  function flush() {
    const body = lines.join('\n').trim()
    if (label !== null || body) {
      sections.push({ label, body })
    }
  }

  for (const line of lyrics.split('\n')) {
    const match = SECTION_TAG.exec(line)
    if (match) {
      flush()
      label = match[1].trim()
      lines = []
    } else {
      lines.push(line)
    }
  }
  flush()
  return sections
}

export function sectionKey(section: LyricsSection): string {
  return `${section.label ?? ''}\n${section.body}`
}

export interface LyricsBlockLine {
  /** Индекс строки в исходном тексте. */
  index: number
  text: string
}

export interface LyricsBlock {
  label: string | null
  /** Индекс строки с тегом `[LABEL]`, у текста до первого тега — null. */
  tagIndex: number | null
  lines: LyricsBlockLine[]
}

/** Блоки текста с исходными индексами строк — для точечной правки строк. */
export function parseLyricsBlocks(lyrics: string): LyricsBlock[] {
  const blocks: LyricsBlock[] = []
  let label: string | null = null
  let tagIndex: number | null = null
  let lines: LyricsBlockLine[] = []

  function flush() {
    if (label !== null || lines.length > 0) {
      blocks.push({ label, tagIndex, lines })
    }
  }

  lyrics.split('\n').forEach((text, index) => {
    const match = SECTION_TAG.exec(text)
    if (match) {
      flush()
      label = match[1].trim()
      tagIndex = index
      lines = []
    } else {
      lines.push({ index, text })
    }
  })
  flush()
  return blocks
}

/** Заменяет `deleteCount` строк начиная с `start` вставкой `text` (разбитой по переносам). */
export function spliceLyricsLines(
  lyrics: string,
  start: number,
  deleteCount: number,
  text: string
): string {
  const lines = lyrics.split('\n')
  lines.splice(start, deleteCount, ...text.split('\n'))
  return lines.join('\n')
}
