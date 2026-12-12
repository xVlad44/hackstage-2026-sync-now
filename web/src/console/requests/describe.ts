// How a request reads on screen: its use, its song, its category. Shared by the table, the queue and the leads.

import type { CatalogueSong, Sale } from "../data";
import { saleCredit, splitArtists } from "../data";
import { DASH, categoryLabel, monthsLabel, platformLabel, territoryLabel, videosLabel } from "../words";

export function describeUse(sale: Sale): { main: string; detail: string } {
  const u = sale.use;
  if (!u) return { main: DASH, detail: "" };
  const main = u.platforms.length ? u.platforms.map(platformLabel).join(", ") : DASH;
  const bits = [
    u.paid === null ? null : u.paid ? "promovare plătită" : "organic",
    territoryLabel(u.territory),
    videosLabel(u.videos),
    monthsLabel(u.months),
  ].filter((b): b is string => !!b);
  return { main, detail: bits.join(" · ") };
}

export function songTitle(sale: Sale, songs: Map<string, CatalogueSong>): string {
  if (sale.song_title) return sale.song_title;
  if (!sale.song_id) return DASH;
  return songs.get(sale.song_id)?.title ?? sale.song_id;
}

export function songArtist(sale: Sale, songs: Map<string, CatalogueSong>): string | null {
  return saleCredit(sale, songs);
}

/** The song's first credited artist ("INNA" in "INNA x Sean Paul"): whose songs a remembered brand covers. */
export function firstArtist(credit: string | null): string | null {
  return splitArtists(credit)[0] ?? null;
}

/** The engine's own label wins ("Pariuri și jocuri de noroc"); the console's word list is the fallback. */
export function saleCategory(sale: Sale): string {
  return sale.category_label ?? categoryLabel(sale.category);
}
