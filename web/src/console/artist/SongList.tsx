// The song column of the artist's console: "Toate piesele mele" pinned on top, a search, one page of songs (8) and
// the pager. A song card names what sets it apart from the artist's other songs (or nothing), and a song that is
// not on offer says so and shows no price. Styles in artist.css (ac-songlist, ac-songpage, ac-pager).

import { useEffect, useMemo, useRef, useState } from "react";
import { MODE_LABEL, countModes, differences } from "../artistData";
import type { Category, Mode, RulesSong } from "../artistData";
import { fmtMoney, plural } from "../words";
import { Legend, Meter } from "./parts";

export const SONGS_PER_PAGE = 8;

/** One page of songs and how many there are in all: everything the list needs to draw. */
export interface SongPage {
  items: RulesSong[];
  start: number;
  total: number;
  size: number;
}

/** Lower case and without diacritics, so "tara" finds "Țară" and "ŞI" finds "și". */
export function fold(text: string): string {
  return text
    .normalize("NFD")
    .replace(/[̀-ͯ]/g, "")
    .toLowerCase()
    .replace(/\s+/g, " ")
    .trim();
}

const matches = (song: RulesSong, q: string) => !q || fold(song.title).includes(q) || (song.artist !== null && fold(song.artist).includes(q));

/** "drepturi de verificat" / "scoasă din catalog", or null for a song on offer. */
export function rightsNote(rights: string | null): string | null {
  if (rights === "to_check") return "drepturi de verificat";
  if (rights === "excluded") return "scoasă din catalog";
  return null;
}

/**
 * Paging in the browser: GET /api/rules sends every song today. When the selection changes from outside, the page
 * that holds the chosen song is shown (the search is cleared if it hides that song); a new search starts at page 1,
 * and clearing the search goes back to the page of the open song.
 */
export function useSongPaging(songs: RulesSong[], selected: string, size = SONGS_PER_PAGE) {
  const [query, setQueryRaw] = useState("");
  const [index, setIndex] = useState(() => {
    const i = songs.findIndex((s) => s.song_id === selected);
    return i < 0 ? 0 : Math.floor(i / size);
  });
  const q = fold(query);
  const found = useMemo(() => songs.filter((s) => matches(s, q)), [songs, q]);
  const pages = Math.max(1, Math.ceil(found.length / size));
  const at = Math.min(index, pages - 1);

  const seen = useRef(selected);
  useEffect(() => {
    if (seen.current === selected) return;
    seen.current = selected;
    if (selected === "all") return;
    let i = found.findIndex((s) => s.song_id === selected);
    if (i < 0) {
      i = songs.findIndex((s) => s.song_id === selected);
      if (i < 0) return;
      setQueryRaw("");
    }
    setIndex(Math.floor(i / size));
  }, [selected, found, songs, size]);

  const page: SongPage = { items: found.slice(at * size, at * size + size), start: at * size, total: found.length, size };
  return {
    query,
    setQuery: (next: string) => {
      setQueryRaw(next);
      const i = fold(next) === "" && selected !== "all" ? songs.findIndex((s) => s.song_id === selected) : -1;
      setIndex(i < 0 ? 0 : Math.floor(i / size));
    },
    page,
    go: (step: -1 | 1) => setIndex(Math.min(Math.max(at + step, 0), pages - 1)),
  };
}

interface Props {
  page: SongPage;
  query: string;
  onQuery: (q: string) => void;
  onPage: (step: -1 | 1) => void;
  selected: string;
  onSelect: (id: string) => void;
  cats: Category[];
  /** Per category, the mode most of the artist's songs have: a card names only what differs from it. */
  usual: Record<string, Mode>;
  allCount: number;
  allMeter: Record<Mode, number>;
}

function differsText(song: RulesSong, usual: Record<string, Mode>, cats: Category[]): string | null {
  const d = differences(song, usual, cats);
  if (d.length === 0) return null;
  if (d.length === 1) return `${d[0]!.cat.label}: ${MODE_LABEL[d[0]!.mode]}`;
  return `Diferă la ${d.length} ${plural(d.length, "categorie", "categorii", "de categorii")}: ${d.map((x) => x.cat.label).join(", ")}`;
}

// Draws one page (a slice and a total), never the whole list, so a server-side page can replace useSongPaging later.
export function SongList({ page, query, onQuery, onPage, selected, onSelect, cats, usual, allCount, allMeter }: Props) {
  const prevRef = useRef<HTMLButtonElement>(null);
  const nextRef = useRef<HTMLButtonElement>(null);
  const stripRef = useRef<HTMLUListElement>(null);
  const { items, start, total, size } = page;
  const first = start === 0;
  const last = start + size >= total;

  // a new page starts at its first card (on the phone the page is a strip that scrolls sideways)
  useEffect(() => {
    stripRef.current?.scrollTo({ left: 0 });
  }, [start, query]);

  // the button that was pressed may now be disabled: keep the focus on the pager
  const turn = (step: -1 | 1) => {
    const endsNow = step === 1 ? start + size * 2 >= total : start - size <= 0;
    onPage(step);
    if (endsNow) requestAnimationFrame(() => (step === 1 ? prevRef : nextRef).current?.focus());
  };

  return (
    <nav className="ac-songlist" aria-label="Piese">
      <button
        type="button"
        className={selected === "all" ? "ac-songcard ac-songcard--all option is-on" : "ac-songcard ac-songcard--all option"}
        aria-current={selected === "all" ? "true" : undefined}
        onClick={() => onSelect("all")}
      >
        <span className="ac-songcard-top">
          <span className="ac-song">Toate piesele mele</span>
          <span className="ac-songcard-price">
            {allCount} {plural(allCount, "piesă", "piese", "de piese")}
          </span>
        </span>
        <Meter c={allMeter} />
        <span className="ac-songcard-note">Schimbă o regulă la toate piesele mele deodată</span>
      </button>

      <Legend />

      <label className="ac-search">
        <span className="visually-hidden">Caută o piesă</span>
        <input
          className="input ac-search-input"
          type="search"
          value={query}
          placeholder="Caută o piesă"
          autoComplete="off"
          spellCheck={false}
          enterKeyHint="search"
          onChange={(e) => onQuery(e.target.value)}
        />
      </label>

      {total === 0 ? (
        <p className="ac-empty ac-songlist-empty">{query.trim() ? `Nicio piesă nu se potrivește cu „${query.trim()}”.` : "Nicio piesă în catalog încă."}</p>
      ) : (
        <ul ref={stripRef} className="ac-songpage">
          {items.map((s) => {
            const c = countModes(s, cats);
            const on = s.song_id === selected;
            const off = rightsNote(s.rights);
            const differs = differsText(s, usual, cats);
            return (
              <li key={s.song_id}>
                <button
                  type="button"
                  className={`ac-songcard option${on ? " is-on" : ""}${off ? " is-off" : ""}`}
                  aria-current={on ? "true" : undefined}
                  onClick={() => onSelect(s.song_id)}
                >
                  <span className="ac-songcard-top">
                    <span className="ac-song">{s.title}</span>
                    {off ? (
                      <span className="ac-songcard-off">{off}</span>
                    ) : (
                      s.price.base !== null && (
                        <span className="ac-songcard-price">
                          <span className="ac-songcard-price-k">preț de bază</span> {fmtMoney(s.price.base, s.price.currency)}
                        </span>
                      )
                    )}
                  </span>
                  <span className="ac-songcard-meta">
                    <Meter c={c} />
                    {differs && <span className="ac-songcard-counts">{differs}</span>}
                  </span>
                </button>
              </li>
            );
          })}
        </ul>
      )}

      {total > 0 && allCount > 1 && (
        <div className="ac-pager" role="group" aria-label="Paginile cu piese">
          <button ref={prevRef} type="button" className="btn btn-secondary" disabled={first} onClick={() => turn(-1)}>
            Pagina anterioară
          </button>
          <span className="ac-pager-count" role="status">
            {start + 1}–{start + items.length} din {total}
          </span>
          <button ref={nextRef} type="button" className="btn btn-secondary" disabled={last} onClick={() => turn(1)}>
            Pagina următoare
          </button>
        </div>
      )}
    </nav>
  );
}
