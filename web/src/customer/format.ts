// Romanian number and time formatting for the phone flow.

const dec1 = new Intl.NumberFormat('ro-RO', { minimumFractionDigits: 1, maximumFractionDigits: 1 })
const int = new Intl.NumberFormat('ro-RO', { maximumFractionDigits: 0 })

/** 104.1 -> "1:44": a place in a song, whole seconds (a customer reads no decimals in a time). */
export function clock(seconds: number): string {
  const s = Math.max(0, Math.floor(Number.isFinite(seconds) ? seconds : 0))
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}`
}

/** A passage of a song: "1:44–1:53". */
export function span(start: number, end: number): string {
  return `${clock(start)}–${clock(end)}`
}

/** 15.2 -> "15,2 s" */
export function secs(seconds: number): string {
  return `${dec1.format(seconds)} s`
}

export function bpm(tempo: number): string {
  return `${int.format(Math.round(tempo))} BPM`
}

export function money(amount: number, currency: string): string {
  return `${int.format(Math.round(amount))} ${currency}`
}

export function megabytes(bytes: number): string {
  return `${dec1.format(bytes / 1_000_000)} MB`
}

export function percent(part: number, total: number): string {
  if (total <= 0) return '0%'
  return `${int.format(Math.min(100, Math.floor((part / total) * 100)))}%`
}

/** "primele 15 secunde", "primele 60 de secunde". */
export function firstSeconds(n: number): string {
  const s = Math.round(n)
  if (s === 1) return 'prima secundă'
  const tail = s % 100
  return s >= 20 && (tail === 0 || tail >= 20) ? `primele ${s} de secunde` : `primele ${s} secunde`
}

/** 1 clip, 2 clipuri, 20 de clipuri. */
export function clips(n: number): string {
  if (n === 1) return '1 clip'
  const tail = n % 100
  return n >= 20 && (tail === 0 || tail >= 20) ? `${n} de clipuri` : `${n} clipuri`
}
