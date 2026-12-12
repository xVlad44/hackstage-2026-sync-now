import { CheckIcon } from '../ui'
import './results.css'

export type SoundMode = 'song' | 'original'

const OPTIONS: { value: SoundMode; label: string }[] = [
  { value: 'song', label: 'Cu piesa' },
  { value: 'original', label: 'Sunetul original' },
]

/** Before and after over the player: the edit with the song, or the customer's own clip with its own sound. */
export default function SoundSwitch({ mode, onMode }: { mode: SoundMode; onMode: (m: SoundMode) => void }) {
  return (
    <div className="segs rs-sound" role="radiogroup" aria-label="Ce asculți">
      {OPTIONS.map((o) => {
        const on = o.value === mode
        return (
          <button
            key={o.value}
            type="button"
            role="radio"
            aria-checked={on}
            className={on ? 'seg is-on' : 'seg'}
            onClick={() => {
              if (!on) onMode(o.value)
            }}
          >
            {on && <CheckIcon />}
            {o.label}
          </button>
        )
      })}
    </div>
  )
}
