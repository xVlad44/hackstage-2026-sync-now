// What the phone flow tells the stage page (same browser, same origin: the split-screen page on the laptop).
// One owner (the lead): the flow posts, the stage page listens, neither edits this file.
// A real phone is another device and sends nothing here; the stage page then reads the newest sale from the API.

export type StageEvent =
  | { type: 'flow_started'; at: string; source?: 'filmed' | 'prepared' | 'words' }
  // `pinned`: the songs come from a saved rehearsal pick (the cut and the render are still made now).
  | { type: 'results_shown'; at: string; pinned?: boolean }
  | { type: 'sale_created'; at: string; sale_id: string; status: string }
  | { type: 'draft_issued'; at: string; sale_id: string; seconds: number | null }
  // Every later change of that request's status the phone learns about: refused after waiting, withdrawn, a lead.
  | { type: 'sale_status'; at: string; sale_id: string; status: string }
  | { type: 'reset'; at: string }

const NAME = 'sync-now-stage'

export function postStage(event: StageEvent): void {
  try {
    const ch = new BroadcastChannel(NAME)
    ch.postMessage(event)
    ch.close()
  } catch {
    // No BroadcastChannel in this browser: the stage page falls back to the API.
  }
}

/** Returns the function that stops listening. */
export function listenStage(fn: (event: StageEvent) => void): () => void {
  let ch: BroadcastChannel | null = null
  try {
    ch = new BroadcastChannel(NAME)
    ch.onmessage = (m: MessageEvent) => {
      const e = m.data as StageEvent | null
      if (e && typeof e === 'object' && typeof e.type === 'string') fn(e)
    }
  } catch {
    ch = null
  }
  return () => {
    if (ch) ch.close()
  }
}
