// Shared flow types and helpers (kept apart from CustomerFlow to avoid import cycles).

import type { ExplainResult, MatchAndRenderRequest, RenderResult, RenderedCandidate, UploadProgress } from '../api'
import type { Account, MatchMeta } from './contracts'

/** The demo accounts the start screen can switch between. When they cannot be loaded the list holds the
 *  built-in account (FALLBACK_ACCOUNT) and `state` is 'error', so the flow never waits on them. */
export interface AccountsState {
  state: 'loading' | 'ready' | 'error'
  list: Account[]
  error?: string
}

/** What a run plays the songs over. A filmed clip may carry the customer's optional words. A rehearsed scene is a
 *  pre-loaded clip that carries the exact request body the engine built for it (`request`), sent unchanged. */
export type Source =
  | { type: 'clip'; file: File; brief?: string }
  | {
      type: 'preloaded'
      clipId: string
      brief: string
      request?: MatchAndRenderRequest | null
      sceneId?: string
      sceneLabel?: string
    }

export type RunPhase = 'uploading' | 'matching' | 'rendering' | 'failed'

export interface Run {
  source: Source
  phase: RunPhase
  upload: UploadProgress | null
  error: string | null
  candidates: RenderedCandidate[]
  jobs: Record<string, RenderResult>
  startedAt: number
  /** The model's reasons, polled after the match; null until the match answers or when there is none. */
  explainId: string | null
  explain: ExplainResult | null
  /** The industry the engine detected and who picked; set when the match answers. */
  meta?: MatchMeta | null
  /** The clip the renders play over, as the match answered it (`clip_url`); null until then or when not sent. */
  clipUrl?: string | null
}

/** The words that went with a run, trimmed; '' when there were none. */
export function briefOf(source: Source): string {
  return (source.brief ?? '').trim()
}

// ---- The demo account the phone opens as (kept on this device only) ----

const ACCOUNT_KEY = 'sync-now.account'

export function readStoredAccountId(): string | null {
  try {
    const v = window.localStorage.getItem(ACCOUNT_KEY)
    return v && v.trim() ? v.trim() : null
  } catch {
    return null
  }
}

export function storeAccountId(id: string | null): void {
  try {
    if (id) window.localStorage.setItem(ACCOUNT_KEY, id)
    else window.localStorage.removeItem(ACCOUNT_KEY)
  } catch {
    // private window or blocked storage: the account is kept for this visit only
  }
}

/** "Băuturi Exemplu" -> "BE": the account's mark. */
export function initialsOf(name: string): string {
  const words = name.trim().split(/\s+/).filter(Boolean)
  const letters = words.slice(0, 2).map((w) => Array.from(w)[0] ?? '')
  return letters.join('').toLocaleUpperCase('ro-RO') || '?'
}

/** The scene asked for in the address (/?scene=<id>), or null. */
export function sceneIdFromUrl(): string | null {
  try {
    const v = new URLSearchParams(window.location.search).get('scene')
    return v && v.trim() ? v.trim() : null
  } catch {
    return null
  }
}

/** A candidate with what the screens show about it. */
export interface SongView {
  candidate: RenderedCandidate
  title: string
  artist: string | null
  tempo: number | null
  job: RenderResult | null
  /** The model's one reason, once it has arrived; replaces the feature reasons. */
  modelReason: string | null
  /** From the catalogue: 'hit', 'new_release' (the launch offer applies) or 'catalogue'. */
  tier?: string | null
  /** Length of the whole song in seconds, for the song map. */
  duration?: number | null
}

/** True when the explanation came from the model and its text should replace the feature reasons. */
export function fromModel(e: ExplainResult | null | undefined): e is ExplainResult {
  return e?.status === 'done' && e.source === 'model'
}

export const MAX_UPLOAD_BYTES = 200 * 1024 * 1024

export function isFinished(job: RenderResult | undefined | null): boolean {
  return job?.status === 'done' || job?.status === 'failed'
}
