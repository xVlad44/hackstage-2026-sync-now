// Shared flow types and helpers (kept apart from CustomerFlow to avoid import cycles).

import type { RenderResult, RenderedCandidate, UploadProgress } from '../api'

export type Source = { type: 'clip'; file: File } | { type: 'preloaded'; clipId: string; brief: string }

export type RunPhase = 'uploading' | 'matching' | 'rendering' | 'failed'

export interface Run {
  source: Source
  phase: RunPhase
  upload: UploadProgress | null
  error: string | null
  candidates: RenderedCandidate[]
  jobs: Record<string, RenderResult>
  startedAt: number
}

/** A candidate with what the screens show about it. */
export interface SongView {
  candidate: RenderedCandidate
  title: string
  artist: string | null
  tempo: number | null
  job: RenderResult | null
}

export const MAX_UPLOAD_BYTES = 200 * 1024 * 1024

export function isFinished(job: RenderResult | undefined | null): boolean {
  return job?.status === 'done' || job?.status === 'failed'
}
