// Romanian number and time formatting for the phone flow.

const dec1 = new Intl.NumberFormat('ro-RO', { minimumFractionDigits: 1, maximumFractionDigits: 1 })
const int = new Intl.NumberFormat('ro-RO', { maximumFractionDigits: 0 })

/** 48.5 -> "0:48,5" */
export function clock(seconds: number): string {
  const s = Math.max(0, seconds)
  const m = Math.floor(s / 60)
  const rest = s - m * 60
  const [whole = '0', frac = '0'] = rest.toFixed(1).split('.')
  return `${m}:${whole.padStart(2, '0')},${frac}`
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
  if (total <= 0) return '0 %'
  return `${int.format(Math.min(100, Math.floor((part / total) * 100)))} %`
}
