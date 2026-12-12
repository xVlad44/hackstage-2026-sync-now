// The song's tier decides whether the launch offer is shown. The flow passes it on the SongView; when it does not
// (an older flow, a saved run), it is read once from the catalogue.

import { useEffect, useState } from 'react'
import type { SongView } from '../model'
import { fetchSongTier, isAbort } from './commerceApi'

/** The tier ('hit', 'new_release', 'catalogue'), null when unknown, undefined while it is being read. */
export function useSongTier(song: SongView): string | null | undefined {
  const given = song.tier
  const songId = song.candidate.song_id
  const [read, setRead] = useState<{ songId: string; tier: string | null } | null>(null)

  useEffect(() => {
    if (given !== undefined) return
    const ac = new AbortController()
    fetchSongTier(songId, ac.signal).then(
      (tier) => setRead({ songId, tier }),
      (e: unknown) => {
        if (!isAbort(e)) setRead({ songId, tier: null })
      },
    )
    return () => ac.abort()
  }, [given, songId])

  if (given !== undefined) return given
  return read && read.songId === songId ? read.tier : undefined
}
