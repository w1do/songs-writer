import type { ReferenceStyleProfile } from '@/types'

const SCHEME_LABELS: Record<string, string> = {
  AABB: 'парная',
  ABAB: 'перекрёстная',
  ABBA: 'опоясывающая',
  ABCB: 'холостая',
  free: 'свободная',
}

function schemeLabel(scheme: string): string {
  const label = SCHEME_LABELS[scheme]
  return label ? `${label} ${scheme}` : scheme
}

function percent(share: number): string {
  return `${Math.round(share * 100)}%`
}

function decimal(value: number): string {
  return Number.isInteger(value) ? String(value) : value.toFixed(1).replace('.', ',')
}

interface ReferenceStyleProfileCardProps {
  profile: ReferenceStyleProfile | null
}

export function ReferenceStyleProfileCard({ profile }: ReferenceStyleProfileCardProps) {
  return (
    <div className="flex flex-col gap-2 rounded-lg border p-3">
      <div>
        <p className="text-sm font-medium">Профиль рифмовки</p>
        <p className="text-xs text-muted-foreground">Это то, что AI видит о манере референса.</p>
      </div>

      {!profile && (
        <p className="text-xs text-muted-foreground">Профиль появится после сохранения или переиндексации.</p>
      )}

      {profile && (
        <>
          {profile.summary && <p className="text-sm text-muted-foreground">{profile.summary}</p>}

          {profile.rhyme && (
            <div className="flex flex-wrap gap-1.5">
              <span className="inline-flex items-center rounded-full bg-muted px-2 py-0.5 text-xs text-muted-foreground">
                {schemeLabel(profile.rhyme.dominant_scheme)}
              </span>
              <span className="inline-flex items-center rounded-full bg-muted px-2 py-0.5 text-xs text-muted-foreground">
                {percent(profile.rhyme.rhymed_line_share)} строк с рифмой
              </span>
              <span className="inline-flex items-center rounded-full bg-muted px-2 py-0.5 text-xs text-muted-foreground">
                {percent(profile.rhyme.multi_syllable_share)} многосложных
              </span>
              {profile.syllables && (
                <span className="inline-flex items-center rounded-full bg-muted px-2 py-0.5 text-xs text-muted-foreground">
                  Слоги {profile.syllables.min}–{profile.syllables.max}, в среднем{' '}
                  {decimal(profile.syllables.mean)}
                </span>
              )}
            </div>
          )}

          {profile.rhyme?.examples && profile.rhyme.examples.length > 0 && (
            <ul className="flex flex-wrap gap-x-3 gap-y-1">
              {profile.rhyme.examples.map((pair, index) => (
                <li key={`${pair.join('-')}-${index}`} className="text-xs text-muted-foreground">
                  {pair.join(' — ')}
                </li>
              ))}
            </ul>
          )}
        </>
      )}
    </div>
  )
}
