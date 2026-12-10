import { useId } from 'react'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import type { ReferenceFolderErrorCode } from '@/lib/reference'

interface ReferencesRequiredDialogProps {
  code: ReferenceFolderErrorCode
  onGoToReferences: () => void
  onSelectFolder: () => void
  onClose: () => void
}

const REASONS: Record<ReferenceFolderErrorCode, string> = {
  reference_folder_required: 'У песни не выбрана папка референсов.',
  reference_folder_empty: 'В выбранной папке нет ни одного референсного текста.',
}

export function ReferencesRequiredDialog({
  code,
  onGoToReferences,
  onSelectFolder,
  onClose,
}: ReferencesRequiredDialogProps) {
  const titleId = useId()

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-labelledby={titleId}
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 p-4"
    >
      <Card className="w-full max-w-lg">
        <CardHeader>
          <CardTitle id={titleId}>Загрузите референсные тексты</CardTitle>
          <CardDescription>
            {REASONS[code]} Загрузите тексты, в которых нравится рифма и подача: ИИ будет ориентироваться на
            них, а не копировать.
          </CardDescription>
        </CardHeader>
        <CardContent className="flex flex-col gap-3">
          <p className="text-sm text-muted-foreground">
            Создайте папку в разделе «Референсы», добавьте тексты вставкой или файлами и вернитесь к песне.
            Пока в папке нет текстов, генерация недоступна.
          </p>
          <div className="flex flex-wrap justify-end gap-2">
            <Button variant="ghost" size="sm" onClick={onClose}>
              Закрыть
            </Button>
            <Button variant="outline" size="sm" onClick={onSelectFolder}>
              Выбрать папку
            </Button>
            <Button size="sm" onClick={onGoToReferences}>
              Перейти к референсам
            </Button>
          </div>
        </CardContent>
      </Card>
    </div>
  )
}
