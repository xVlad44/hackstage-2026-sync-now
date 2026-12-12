import { afterEach, beforeAll, describe, expect, it } from 'vitest'
import {
  ApiError,
  api,
  mediaUrl,
  normaliseOptions,
  normalisePreloaded,
  normaliseQuote,
  setFetcher,
  tempoFromBeats,
  videoUrlOf,
  type RenderResult,
  type SaleUse,
} from './api'
import { readMatchMeta } from './customer/contracts'
import { mockFetch, setMockSpeed } from './mock'

const use: SaleUse = { platforms: ['tiktok', 'instagram'], paid: false, territory: 'RO', videos: 1, months: 12 }

beforeAll(() => {
  setMockSpeed(0.01)
  setFetcher(mockFetch)
})

afterEach(() => {
  setFetcher(mockFetch)
})

async function waitForJob(jobId: string): Promise<RenderResult> {
  for (let i = 0; i < 200; i++) {
    const r = await api.job(jobId)
    if (r.status === 'done' || r.status === 'failed') return r
    await new Promise((res) => setTimeout(res, 5))
  }
  throw new Error('job never finished')
}

describe('api client against the mock', () => {
  it('uploads a clip and reports progress up to the full size', async () => {
    const seen: number[] = []
    const file = new Blob([new Uint8Array(1000)], { type: 'video/mp4' })
    const up = await api.uploadClip(file, (p) => seen.push(p.loaded))
    expect(up.clip_id).toMatch(/^c_\d+$/)
    expect(up.clip_path).toBe(`clips/${up.clip_id}.mp4`)
    expect(seen.length).toBeGreaterThan(1)
    expect(seen.at(-1)).toBe(1000)
  })

  it('matches and renders: candidates with a cut and a job each, jobs finish with a video', async () => {
    const res = await api.matchAndRender({ preloaded: 'pre-cana', brief: 'cafenea dimineața', customer_kind: 'agency' })
    expect(res.candidates.length).toBeGreaterThan(0)
    expect(res.candidates.length).toBeLessThanOrEqual(3)
    for (const c of res.candidates) {
      expect(c.job_id).toBeTruthy()
      expect(c.cut.end).toBeGreaterThan(c.cut.start)
      expect(c.cut.length).toBeLessThanOrEqual(10.0 + 1e-9)
      expect(c.cut.beats[0]).toBe(0)
      expect(c.reasons.length).toBeGreaterThan(0)
    }
    const first = await waitForJob(res.candidates[0]!.job_id)
    expect(first.status).toBe('done')
    expect(videoUrlOf(first)).toBeTruthy()
  })

  it('sends no category and reads the detected one from the answer', async () => {
    const res = await api.matchAndRender({ preloaded: 'pre-cana', brief: null, customer_kind: 'local_brand', category: null })
    const meta = readMatchMeta(res)
    expect(meta.categoryUsed).toBe('coffee')
    expect(meta.detected?.source).toBe('model')
    expect(meta.confirm.needed).toBe(false)
    expect(meta.pinned).toBe(false)
  })

  it('reports a failed render with its error', async () => {
    const res = await api.matchAndRender({ preloaded: 'pre-cana', brief: 'test eșec', customer_kind: 'agency' })
    const second = await waitForJob(res.candidates[1]!.job_id)
    expect(second.status).toBe('failed')
    expect(second.error).toBeTruthy()
  })

  it('returns options, preloaded clips and the catalogue in the documented shapes', async () => {
    const opts = await api.options()
    expect(opts.customer_kinds.map((k) => k.value)).toEqual(['local_brand', 'festival_sponsor', 'creator_brand_deal', 'agency'])
    expect(opts.categories.map((c) => c.value)).toContain('other')
    expect(opts.platforms.length).toBeGreaterThan(0)
    const clips = await api.preloadedClips()
    expect(clips.length).toBeGreaterThan(0)
    expect(clips[0]!.clip_id).toBeTruthy()
    const cat = await api.catalogue()
    expect(cat.songs.every((s) => ['clear', 'to_check', 'excluded'].includes(s.rights))).toBe(true)
  })

  it('quotes an example price that moves with the use', async () => {
    const a = await api.quote({ song_id: 'demo-01', customer_kind: 'agency', category: 'coffee', use })
    const b = await api.quote({ song_id: 'demo-01', customer_kind: 'agency', category: 'coffee', use: { ...use, paid: true, territory: 'CEE' } })
    expect(a.price.example).toBe(true)
    expect(a.price.currency).toBe('EUR')
    expect(b.price.amount).toBeGreaterThan(a.price.amount)
  })

  it('issues a draft licence, and refuses by the artist rule', async () => {
    const startedAt = new Date(Date.now() - 30_000).toISOString()
    const ok = await api.createSale({
      customer_kind: 'festival_sponsor',
      customer_name: 'Cafea Exemplu',
      category: 'coffee',
      song_id: 'demo-01',
      use,
      flow_started_at: startedAt,
    })
    expect(ok.status).toBe('draft_issued')
    expect(ok.licence_id).toMatch(/^SN-2026-\d{4}$/)
    expect(ok.price.example).toBe(true)
    expect(ok.seconds_to_draft).toBeGreaterThanOrEqual(30)

    const no = await api.createSale({ customer_kind: 'agency', customer_name: '', category: 'betting', song_id: 'demo-01', use })
    expect(no.status).toBe('refused')
    expect(no.refusal_reason).toContain('pariuri')

    const list = await api.sales()
    expect(list[0]!.sale_id).toBe(no.sale_id)
  })

  it('throws ApiError with the server detail on an error status', async () => {
    await expect(api.job('r_missing')).rejects.toMatchObject({ status: 404 })
    await expect(api.job('r_missing')).rejects.toBeInstanceOf(ApiError)
  })

  it('throws a network ApiError when the server is down', async () => {
    setFetcher(() => Promise.reject(new TypeError('fetch failed')))
    await expect(api.options()).rejects.toMatchObject({ status: 0 })
  })
})

describe('normalisers and helpers', () => {
  it('accepts preloaded clips as a list or wrapped, with id aliases', () => {
    expect(normalisePreloaded([{ id: 'a', name: 'Cană' }])).toEqual([
      { clip_id: 'a', title: 'Cană', clip_path: undefined, duration: undefined, video_url: undefined, poster_url: undefined },
    ])
    expect(normalisePreloaded({ clips: [{ clip_id: 'b', clip_path: 'clips/preloaded/b.mp4' }] })[0]).toMatchObject({
      clip_id: 'b',
      video_url: '/media/clips/preloaded/b.mp4',
    })
    expect(normalisePreloaded(null)).toEqual([])
  })

  it('falls back to default options for missing lists', () => {
    const o = normaliseOptions({ platforms: ['tiktok'] })
    expect(o.platforms).toEqual([{ value: 'tiktok', label: 'tiktok' }])
    expect(o.territories.length).toBeGreaterThan(0)
    expect(o.months).toContain(12)
  })

  it('reads a quote flat or nested and always marks it as an example', () => {
    expect(normaliseQuote({ amount: 99, currency: 'EUR' }).price).toEqual({ amount: 99, currency: 'EUR', example: true })
    expect(normaliseQuote({ price: { amount: 120 } }).price.amount).toBe(120)
    expect(() => normaliseQuote({})).toThrow(ApiError)
  })

  it('builds media URLs and tempo', () => {
    expect(mediaUrl('renders/r_001.mp4')).toBe('/media/renders/r_001.mp4')
    expect(mediaUrl('/media/x.mp4')).toBe('/media/x.mp4')
    expect(videoUrlOf({ video_path: 'renders/r_002.mp4' })).toBe('/media/renders/r_002.mp4')
    expect(videoUrlOf({ video_url: '/media/a.mp4', video_path: 'renders/b.mp4' })).toBe('/media/a.mp4')
    expect(Math.round(tempoFromBeats([0, 0.6, 1.2, 1.8])!)).toBe(100)
    expect(tempoFromBeats([0])).toBeNull()
  })
})
