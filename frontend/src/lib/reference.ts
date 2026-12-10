export const REFERENCE_EXTENSIONS = ['.mp3', '.wav', '.m4a', '.flac']

export const REFERENCE_MAX_BYTES = 20 * 1024 * 1024

export function validateReferenceFile(file: File): string | null {
  const name = file.name.toLowerCase()
  if (!REFERENCE_EXTENSIONS.some((extension) => name.endsWith(extension))) {
    return 'Поддерживаются форматы: MP3, WAV, M4A, FLAC'
  }
  if (file.size > REFERENCE_MAX_BYTES) {
    return 'Файл больше 20 МБ'
  }
  return null
}

export const REFERENCE_TEXT_EXTENSIONS = ['.txt', '.md', '.docx', '.pdf', '.rtf']

export type ReferenceFolderErrorCode = 'reference_folder_required' | 'reference_folder_empty'

export function isReferenceFolderErrorCode(code: string | null | undefined): code is ReferenceFolderErrorCode {
  return code === 'reference_folder_required' || code === 'reference_folder_empty'
}

export interface ReferenceTextFileProblem {
  code: 'unsupported_format' | 'empty_file'
  message: string
}

export function validateReferenceTextFile(file: File): ReferenceTextFileProblem | null {
  const name = file.name.toLowerCase()
  if (!REFERENCE_TEXT_EXTENSIONS.some((extension) => name.endsWith(extension))) {
    return {
      code: 'unsupported_format',
      message: 'Поддерживаются форматы: TXT, MD, DOCX, PDF, RTF',
    }
  }
  if (file.size === 0) {
    return { code: 'empty_file', message: 'Файл пустой' }
  }
  return null
}
