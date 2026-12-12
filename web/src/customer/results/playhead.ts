// The player's current time, handed to whoever listens without re-rendering the whole results screen each frame.

export type TimeListener = (time: number, duration: number) => void

export interface Playhead {
  emit: TimeListener
  subscribe: (fn: TimeListener) => () => void
}

export function createPlayhead(): Playhead {
  const listeners = new Set<TimeListener>()
  let last: [number, number] = [0, 0]
  return {
    emit: (time, duration) => {
      last = [Number.isFinite(time) ? time : 0, Number.isFinite(duration) ? duration : 0]
      for (const fn of listeners) fn(last[0], last[1])
    },
    subscribe: (fn) => {
      listeners.add(fn)
      fn(last[0], last[1])
      return () => {
        listeners.delete(fn)
      }
    },
  }
}
