// The song column of the artist's console: "Toate piesele" pinned on top, a search, one page of songs (8) and the
// pager. Styles in artist.css (ac-songlist, ac-songpage, ac-pager).

import { useEffect, useMemo, useRef, useState } from "react";
import { countModes } from "../artistData";
import type { Category, Mode, RulesSong } from "../artistData";
import { fmtMoney, plural } from "../words";
import { Meter } from "./parts";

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

/**
 * Paging in the browser: GET /api/rules sends every song today. When the selection changes from outside, the page
 * that holds the chosen song is shown (the search is cleared if it hides that song); a new search starts at page 1.
 */
export function useSongPaging(songs: RulesSong[], selected: string, size = SONGS_PER_PAGE) {
  const [query, setQueryRaw] = useState("");
  const [index, setIndex] = useState(0);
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
      setIndex(0);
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
  allCount: number;
  allMeter: Record<Mode, number>;
}

// Draws one page (a slice and a total), never the whole list, so a server-side page can replace useSongPaging later.
export function SongList({ page, query, onQuery, onPage, selected, onSelect, cats, allCount, allMeter }: Props) {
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
          <span className="ac-song">Toate piesele</span>
          <span className="ac-songcard-price">
            {allCount} {plural(allCount, "piesă", "piese", "de piese")}
          </span>
        </span>
        <Meter c={allMeter} />
        <span className="ac-muted">Regulile de bază pentru tot catalogul</span>
      </button>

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
            return (
              <li key={s.song_id}>
                <button
                  type="button"
                  className={on ? "ac-songcard option is-on" : "ac-songcard option"}
                  aria-current={on ? "true" : undefined}
                  onClick={() => onSelect(s.song_id)}
                >
                  <span className="ac-songcard-top">
                    <span className="ac-song">{s.title}</span>
                    {s.price.base !== null && (
                      <span className="ac-songcard-price">
                        {fmtMoney(s.price.base, s.price.currency)} <span className="ac-songcard-ex">exemplu</span>
                      </span>
                    )}
                  </span>
                  <span className="ac-songcard-meta">
                    <Meter c={c} />
                    <span className="ac-songcard-counts">
                      {c.approval} cu acord · {c.refused} niciodată
                    </span>
                  </span>
                </button>
              </li>
            );
          })}
        </ul>
      )}

      {total > 0 && (
        <div className="ac-pager" role="group" aria-label="Paginile cu piese">
          <button ref={prevRef} type="button" className="btn btn-secondary" disabled={first} onClick={() => turn(-1)}>
            Înapoi
          </button>
          <span className="ac-pager-count" role="status">
            {start + 1}–{start + items.length} din {total}
          </span>
          <button ref={nextRef} type="button" className="btn btn-secondary" disabled={last} onClick={() => turn(1)}>
            Înainte
          </button>
        </div>
      )}
    </nav>
  );
}
