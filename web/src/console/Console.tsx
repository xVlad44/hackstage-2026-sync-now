// The label's console: "Tocmai acum" (the newest request of the last ten minutes, whatever happened to it), the
// requests waiting for agreement (read on their own, oldest first), the big campaigns
// prepared for the partnerships team right under them, today's measured figures, the list of requests and drafts
// (search, status filters, 25 rows at a time; each row opens to its montage, trail and actions), customer kinds
// since the start, demand, the artists' rules and brands, the songs' rights and the song finder.
// Requests are read every two seconds (CONTRACTS decision 6, no websockets); the catalogue every minute and once
// more when a part of the page fires "sn:catalogue-changed" after a write that changes it.
// ?mock=1 swaps in built-in example data (?mock=1&mockfail=1 also makes every write fail). ?artist=<name> filters
// the console to one artist. ?stage=1 is the projector's view: the queue, the big campaigns and the list, nothing else.

import { Fragment, useCallback, useEffect, useMemo, useRef, useState } from "react";
import type { Dispatch, MouseEvent, SetStateAction } from "react";
import { Link, useSearchParams } from "react-router-dom";
import "./console.css";
import "./artist.css";
import {
  apiSource,
  artistKey,
  catalogueArtists,
  countKinds,
  createMockSource,
  creditsInclude,
  saleCredit,
  CUSTOMER_KINDS,
  SALES_LIMIT,
} from "./data";
import type { CatalogueSong, CustomerKind, Sale, Source, Summary } from "./data";
import {
  DASH,
  categoryLabel,
  fmtInt,
  fmtMoney,
  fmtPct,
  fmtTime,
  fmtWhen,
  kindLabel,
  kindPlural,
  personDecisionText,
  plural,
  rightsLabel,
  tierLabel,
} from "./words";
import { useSaleActions } from "./requests/actions";
import type { ActState } from "./requests/actions";
import { ArtistPicker } from "./requests/ArtistView";
import { useAssist } from "./requests/Assist";
import type { Assist } from "./requests/Assist";
import { clearanceProgress } from "./requests/Clearance";
import { SaleDetailPanel } from "./requests/Detail";
import { describeUse, saleCategory, songArtist, songTitle } from "./requests/describe";
import { LeadsSection } from "./requests/Leads";
import { NowStrip, arrivalText } from "./requests/Now";
import { SplitLine } from "./requests/Split";
import { QueueSection, noteText } from "./requests/Queue";
import type { DecideHandlers } from "./requests/Queue";
import { NARROW, NewTabIcon, Notice, Retry, StatusChip, useMedia, useReducedMotion } from "./requests/ui";
import TodaySection from "./sections/TodaySection";
import DemandSection from "./sections/DemandSection";
import RulesSection from "./sections/RulesSection";
import BrandsSection from "./sections/BrandsSection";
import CatalogueTagsSection from "./sections/CatalogueTagsSection";
import FindSongSection from "./sections/FindSongSection";

const POLL_MS = 2000;
const CATALOGUE_MS = 60_000;
const CATALOGUE_RETRY_MS = 10_000;
const NEW_MS = 6000;
const PAGE = 25;
const SONGS_FIRST = 12;
/** Any part of the page fires this on `window` after a write that changes the catalogue (a rule, a price). */
const CATALOGUE_CHANGED = "sn:catalogue-changed";

// ---------- polling ----------

interface Res<T> {
  data: T | null;
  failed: boolean; // the last attempt failed
}

const empty = <T,>(): Res<T> => ({ data: null, failed: false });

function settle<T>(set: Dispatch<SetStateAction<Res<T>>>, r: PromiseSettledResult<T> | undefined) {
  if (!r) return;
  set((p) => (r.status === "fulfilled" ? { data: r.value, failed: false } : { ...p, failed: true }));
}

function useConsoleData(source: Source) {
  const [sales, setSales] = useState<Res<Sale[]>>(empty);
  const [pending, setPending] = useState<Res<Sale[]>>(empty);
  const [leads, setLeads] = useState<Res<Sale[]>>(empty);
  const [summary, setSummary] = useState<Res<Summary>>(empty);
  const [catalogue, setCatalogue] = useState<Res<CatalogueSong[]>>(empty);
  const [lastOk, setLastOk] = useState<Date | null>(null);
  const [attempt, setAttempt] = useState(0);
  const [catAttempt, setCatAttempt] = useState(0);
  const [retrying, setRetrying] = useState(false);

  // Requests: the live list, the queue and the big campaigns each read on their own, every two seconds.
  useEffect(() => {
    let alive = true;
    let timer: number | undefined;
    const loop = async () => {
      const [a, b, c, d] = await Promise.allSettled([
        source.sales(),
        source.sales("pending_approval"),
        source.sales("lead"),
        source.summary(),
      ]);
      if (!alive) return;
      settle(setSales, a);
      settle(setPending, b);
      settle(setLeads, c);
      settle(setSummary, d);
      if ([a, b, c, d].some((r) => r.status === "fulfilled")) setLastOk(new Date());
      setRetrying(false);
      timer = window.setTimeout(loop, POLL_MS);
    };
    void loop();
    return () => {
      alive = false;
      window.clearTimeout(timer);
    };
  }, [source, attempt]);

  // The catalogue changes rarely: every minute (sooner after a failure), and once after a write that changes it.
  useEffect(() => {
    let alive = true;
    let timer: number | undefined;
    const loop = async () => {
      const [c] = await Promise.allSettled([source.catalogue()]);
      if (!alive) return;
      settle(setCatalogue, c);
      if (c?.status === "fulfilled") setLastOk(new Date());
      timer = window.setTimeout(loop, c?.status === "fulfilled" ? CATALOGUE_MS : CATALOGUE_RETRY_MS);
    };
    void loop();
    return () => {
      alive = false;
      window.clearTimeout(timer);
    };
  }, [source, catAttempt]);

  useEffect(() => {
    const again = () => setCatAttempt((n) => n + 1);
    window.addEventListener(CATALOGUE_CHANGED, again);
    return () => window.removeEventListener(CATALOGUE_CHANGED, again);
  }, []);

  const retry = useCallback(() => {
    setRetrying(true);
    setAttempt((n) => n + 1);
    setCatAttempt((n) => n + 1);
  }, []);
  /** Read the requests again now (after someone else decided first). */
  const refresh = useCallback(() => setAttempt((n) => n + 1), []);

  return { sales, pending, leads, summary, catalogue, lastOk, retry, retrying, refresh };
}

/** Marks rows that arrived after the first load, for a few seconds. */
function useNewRows(sales: Sale[] | null) {
  const known = useRef<Set<string> | null>(null);
  const [fresh, setFresh] = useState<Set<string>>(() => new Set());
  const [announce, setAnnounce] = useState("");

  useEffect(() => {
    if (!sales) return;
    if (!known.current) {
      known.current = new Set(sales.map((s) => s.sale_id));
      return;
    }
    const seen = known.current;
    const added = sales.filter((s) => !seen.has(s.sale_id));
    if (!added.length) return;
    added.forEach((s) => seen.add(s.sale_id));
    const ids = added.map((s) => s.sale_id);
    setFresh((prev) => new Set([...prev, ...ids]));
    // Said once, politely, in the words of "Tocmai acum" ("Cerere nouă: Băuturi Exemplu, emis pe loc").
    const first = added.find((s) => !s.seed);
    if (first) setAnnounce(arrivalText(first));
    window.setTimeout(() => {
      setFresh((prev) => {
        const next = new Set(prev);
        ids.forEach((id) => next.delete(id));
        return next;
      });
    }, NEW_MS);
  }, [sales]);

  return { fresh, announce };
}

// ---------- small pieces ----------

function SearchField({
  label,
  value,
  onChange,
  placeholder,
}: {
  label: string;
  value: string;
  onChange: (v: string) => void;
  placeholder: string;
}) {
  return (
    <label className="cn-search">
      <span className="cn-label">{label}</span>
      <input
        type="search"
        className="input cn-input"
        value={value}
        onChange={(e) => onChange(e.target.value)}
        placeholder={placeholder}
        autoComplete="off"
        spellCheck={false}
      />
    </label>
  );
}

// ---------- sections ----------

/** Requests per kind of customer. Never "today": the server counts every request since the start; an artist's
 *  view counts the rows the console has, and says so when the list is cut at the server's limit. */
export function KindsSection({
  counts,
  cut,
  loading,
  artist,
}: {
  counts: Partial<Record<CustomerKind, number>> | null;
  cut: boolean;
  loading: boolean;
  artist: string | null;
}) {
  const total = counts ? CUSTOMER_KINDS.reduce((a, k) => a + (counts[k] ?? 0), 0) : 0;
  const scope = cut ? `Din ultimele ${SALES_LIMIT} de cereri` : "De la început";
  return (
    <section className="cn-section" aria-labelledby="cn-kinds-h">
      <h2 id="cn-kinds-h">Cereri după tipul clientului</h2>
      <p className="cn-sub">
        {counts
          ? `${scope}, toate stările: ${fmtInt(total)} ${plural(total, "cerere", "cereri", "de cereri")}${artist ? ` pentru piesele cu ${artist}` : ""}.`
          : "De la început, toate stările."}
      </p>
      {loading && (
        <Notice>
          <p role="status">Încărcăm cererile.</p>
        </Notice>
      )}
      {counts && total === 0 && (
        <Notice>
          <p>Nicio cerere încă. Prima apare aici în câteva secunde.</p>
        </Notice>
      )}
      {counts && total > 0 && (
        <ul className="cn-kinds">
          {CUSTOMER_KINDS.map((k) => {
            const n = counts[k] ?? 0;
            const share = total > 0 ? n / total : 0;
            return (
              <li key={k} className="cn-kind">
                <span className="cn-kind__name">{kindPlural(k)}</span>
                <span className="cn-kind__n cn-num">
                  {fmtInt(n)}{" "}
                  <span className="cn-muted cn-plain">
                    {plural(n, "cerere", "cereri", "de cereri")}, {fmtPct(share)}
                  </span>
                </span>
                <span className="cn-kind__track" aria-hidden="true">
                  {share > 0 && <span className="cn-kind__bar" style={{ width: `${share * 100}%` }} />}
                </span>
              </li>
            );
          })}
        </ul>
      )}
    </section>
  );
}

type FilterId = "all" | "draft_issued" | "pending_approval" | "refused" | "revoked" | "lead";

const FILTERS: { id: FilterId; label: string }[] = [
  { id: "all", label: "Toate" },
  { id: "draft_issued", label: "Drafturi emise" },
  { id: "pending_approval", label: "Așteaptă acordul" },
  { id: "refused", label: "Refuzate" },
  { id: "revoked", label: "Drafturi retrase" },
  { id: "lead", label: "Campanii mari" },
];

const passes = (s: Sale, f: FilterId) => f === "all" || s.status === f;

export function SalesSection({
  sales,
  cut,
  failed,
  songs,
  fresh,
  onRetry,
  retrying,
  source,
  acts,
  onRevoke,
  handlers,
  gone,
  artist,
  assist,
  reveal,
}: {
  sales: Sale[] | null;
  /** The server's list stopped at SALES_LIMIT rows: there are older ones. */
  cut: boolean;
  failed: boolean;
  songs: Map<string, CatalogueSong>;
  fresh: Set<string>;
  onRetry: () => void;
  retrying: boolean;
  source: Source;
  acts: Record<string, ActState>;
  onRevoke: (sale: Sale) => void;
  handlers: DecideHandlers;
  gone: Set<string>;
  artist: string | null;
  assist: Assist;
  /** "Arată cererea" in "Tocmai acum": show this row, open, in view. */
  reveal: { id: string; key: number } | null;
}) {
  const reduced = useReducedMotion();
  const [open, setOpen] = useState<Set<string>>(() => new Set());
  const [query, setQuery] = useState("");
  const [filter, setFilter] = useState<FilterId>("all");
  const [shown, setShown] = useState(PAGE);
  const focusNext = useRef<string | null>(null);

  const toggle = useCallback((id: string) => {
    setOpen((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  }, []);

  useEffect(() => {
    setShown(PAGE);
  }, [query, filter, artist]);

  // "Arată cererea": clear the search and the filter (the row is the newest, so it is on the first page), open it,
  // bring it into view and put the focus on its button.
  useEffect(() => {
    if (!reveal) return;
    setQuery("");
    setFilter("all");
    setOpen((prev) => new Set(prev).add(reveal.id));
    const t = window.setTimeout(() => {
      const el = document.getElementById(`cn-open-${reveal.id}`);
      if (!el) return;
      el.scrollIntoView({ block: "center", behavior: reduced ? "auto" : "smooth" });
      el.focus({ preventScroll: true });
    }, 80);
    return () => window.clearTimeout(t);
    // Only a new press (a new key) reveals; the motion setting is read as it is then.
  }, [reveal?.key]);

  // After "Arată încă 25" the focus goes to the first row that was added.
  useEffect(() => {
    const id = focusNext.current;
    if (!id) return;
    focusNext.current = null;
    document.getElementById(`cn-open-${id}`)?.focus();
  }, [shown]);

  const searched = useMemo(() => {
    if (!sales) return null;
    const q = artistKey(query);
    if (!q) return sales;
    return sales.filter((s) =>
      artistKey([s.customer_name, songTitle(s, songs), songArtist(s, songs), s.licence_id].filter(Boolean).join(" ")).includes(q),
    );
  }, [sales, query, songs]);
  const counts = useMemo(
    () => FILTERS.map((f) => (searched ? searched.filter((s) => passes(s, f.id)).length : 0)),
    [searched],
  );
  const matched = useMemo(() => searched?.filter((s) => passes(s, filter)) ?? null, [searched, filter]);
  const visible = matched ? matched.slice(0, shown) : null;
  const narrowed = query.trim() !== "" || filter !== "all";
  const narrow = useMedia(NARROW);
  // The same bases as "Azi, măsurat" and "Cererea pe categorii": every row, the pre-loaded ones too.
  const todayCount = useMemo(() => {
    if (!sales) return 0;
    const start = new Date();
    start.setHours(0, 0, 0, 0);
    return sales.filter((s) => s.created_at && new Date(s.created_at).getTime() >= start.getTime()).length;
  }, [sales]);
  const splitNote = sales?.find((s) => s.split_note)?.split_note ?? null;

  return (
    <section className="cn-section" aria-labelledby="cn-sales-h">
      <div className="cn-section__head">
        <div>
          <h2 id="cn-sales-h">Cereri și drafturi</h2>
          <p className="cn-sub">
            Cele mai noi sus{artist ? `, doar piesele cu ${artist}` : ""}. Deschide un rând pentru montaj, istoric și
            decizie. Fiecare document emis este un draft de licență.
          </p>
        </div>
        {sales && sales.length > 0 && splitNote && (
          <div className="cn-split-key">
            {/* The engine's note, once for the list (each opened request repeats it under its own split). */}
            <p className="cn-small">{splitNote}</p>
          </div>
        )}
      </div>

      {failed && sales && (
        <Notice>
          <p>Lista nu s-a actualizat la ultima încercare. Rândurile de mai jos sunt ultimele primite.</p>
        </Notice>
      )}

      {!sales && !failed && (
        <Notice>
          <p role="status">Încărcăm cererile.</p>
        </Notice>
      )}

      {!sales && failed && (
        <Notice>
          <p>Cererile nu au putut fi citite de la server.</p>
          <Retry onRetry={onRetry} retrying={retrying} />
        </Notice>
      )}

      {sales && sales.length === 0 && (
        <Notice>
          <p>
            {artist
              ? `Nicio cerere încă pentru piesele cu ${artist}.`
              : "Nicio cerere încă. Prima apare aici în câteva secunde."}
          </p>
        </Notice>
      )}

      {sales && sales.length > 0 && (
        <>
          <div className="cn-find">
            <SearchField
              label="Caută o cerere"
              value={query}
              onChange={setQuery}
              placeholder={narrow ? "Brand, piesă sau nr. draft" : "Brand, piesă, artist sau număr de draft"}
            />
            <div className="chips cn-filters" role="group" aria-label="Arată după stare">
              {FILTERS.map((f, i) => (
                <button
                  key={f.id}
                  type="button"
                  className={`chip cn-filter${filter === f.id ? " is-on" : ""}`}
                  aria-pressed={filter === f.id}
                  onClick={() => setFilter(f.id)}
                >
                  {f.label} <span className="cn-num cn-filter__n">{fmtInt(counts[i] ?? 0)}</span>
                </button>
              ))}
            </div>
          </div>
          <p className="cn-small">
            {matched
              ? `${matched.length > (visible?.length ?? 0) ? `Se văd primele ${fmtInt(visible?.length ?? 0)} din ` : ""}${fmtInt(matched.length)} ${plural(matched.length, "cerere", "cereri", "de cereri")}${
                  narrowed ? "" : `${cut ? "" : " de la început"}, ${fmtInt(todayCount)} azi`
                }.`
              : ""}
            {cut ? ` Ultimele ${SALES_LIMIT} de cereri: căutarea și filtrele lucrează doar pe acestea.` : ""}
          </p>
        </>
      )}

      {matched && matched.length === 0 && sales && sales.length > 0 && (
        <Notice>
          <p>{query.trim() ? `Nicio cerere nu se potrivește cu „${query.trim()}”.` : "Nicio cerere în această stare."}</p>
          {narrowed && (
            <button
              type="button"
              className="cn-btn"
              onClick={() => {
                setQuery("");
                setFilter("all");
              }}
            >
              Arată toate cererile
            </button>
          )}
        </Notice>
      )}

      {visible && visible.length > 0 && (
        <table className="cn-table cn-table--sales">
          <caption className="cn-sr">Cererile și drafturile, cele mai noi primele. Fiecare rând se deschide.</caption>
          <thead>
            <tr>
              <th scope="col">Când</th>
              <th scope="col">Client</th>
              <th scope="col">Categorie</th>
              <th scope="col">Piesa</th>
              <th scope="col">Utilizare</th>
              <th scope="col" className="cn-r">
                Preț
              </th>
              <th scope="col">Împărțire</th>
              <th scope="col">Stare</th>
              <th scope="col">Detalii</th>
            </tr>
          </thead>
          <tbody>
            {visible.map((s) => (
              <SaleRow
                key={s.sale_id}
                sale={s}
                isNew={fresh.has(s.sale_id)}
                songs={songs}
                open={open.has(s.sale_id)}
                onToggle={toggle}
                source={source}
                act={acts[s.sale_id] ?? null}
                onRevoke={onRevoke}
                handlers={handlers}
                gone={gone.has(s.sale_id)}
                assist={assist}
              />
            ))}
          </tbody>
        </table>
      )}

      {matched && visible && matched.length > visible.length && (
        <div className="cn-more">
          <button
            type="button"
            className="cn-btn"
            onClick={() => {
              focusNext.current = matched[shown]?.sale_id ?? null;
              setShown((n) => n + PAGE);
            }}
          >
            Arată încă {fmtInt(Math.min(PAGE, matched.length - visible.length))}
          </button>
        </div>
      )}
    </section>
  );
}

function SaleRow({
  sale,
  isNew,
  songs,
  open,
  onToggle,
  source,
  act,
  onRevoke,
  handlers,
  gone,
  assist,
}: {
  sale: Sale;
  isNew: boolean;
  songs: Map<string, CatalogueSong>;
  open: boolean;
  onToggle: (id: string) => void;
  source: Source;
  act: ActState | null;
  onRevoke: (sale: Sale) => void;
  handlers: DecideHandlers;
  gone: boolean;
  assist: Assist;
}) {
  const use = describeUse(sale);
  const title = songTitle(sale, songs);
  const credit = songArtist(sale, songs);
  const refused = sale.status === "refused";
  const lead = sale.status === "lead";
  const revoked = sale.status === "revoked";
  const song = sale.song_id ? songs.get(sale.song_id) : undefined;
  // The song's "Niciodată" list, only on a request the rule itself refused (not one a person refused).
  const songRules =
    refused && sale.decision?.rule === "refused" && song?.refused_categories?.length
      ? song.refused_categories.map(categoryLabel).join(", ")
      : null;
  const by = sale.decision?.by ?? null;
  // "Aprobată de casa de discuri" under the status; not under a refusal whose reason already says who refused
  // ("Refuzată de casa de discuri la acord").
  const reasonNamesWho = refused && /\bde (casa de discuri|artist)\b/i.test(sale.refusal_reason ?? "");
  const decidedLine = (by === "label" || by === "artist") && !reasonNamesWho ? personDecisionText(by, sale.status) : null;
  const detailId = `cn-detail-${sale.sale_id}`;
  const brand = sale.customer_name ?? DASH;
  const platforms = sale.status === "draft_issued" ? clearanceProgress(sale.clearance) : null;

  const onRowClick = (e: MouseEvent<HTMLTableRowElement>) => {
    const target = e.target as HTMLElement;
    if (target.closest("button, a, input, select, label, video")) return;
    if (window.getSelection()?.toString()) return; // selecting text is not a click on the row
    onToggle(sale.sale_id);
  };

  return (
    <Fragment>
      <tr
        className={`cn-row cn-row--openable${isNew ? " cn-row--new" : ""}${refused ? " cn-row--refused" : ""}${revoked ? " cn-row--revoked" : ""}${open ? " cn-row--open" : ""}`}
        onClick={onRowClick}
      >
        <td data-label="Când">
          <span className="cn-num cn-plain">{fmtWhen(sale.created_at, undefined, false)}</span>
          {isNew && (
            <span className="cn-new">
              <span className="cn-dot" aria-hidden="true" />
              nouă
            </span>
          )}
          {sale.licence_id && <span className="cn-id cn-num">{sale.licence_id}</span>}
        </td>
        <td data-label="Client">
          <span className="cn-strong">{brand}</span>
          <span className="cn-small">{kindLabel(sale.customer_kind)}</span>
        </td>
        <td data-label="Categorie">{saleCategory(sale)}</td>
        <td data-label="Piesa">
          {title}
          {credit && <span className="cn-small">{credit}</span>}
        </td>
        <td data-label="Utilizare">
          {use.main}
          {use.detail && <span className="cn-small">{use.detail}</span>}
        </td>
        <td data-label="Preț" className="cn-r">
          {sale.price && !refused && !lead ? (
            <>
              <span className="cn-num cn-nowrap">{fmtMoney(sale.price.amount, sale.price.currency)}</span>
              {revoked && <span className="cn-small">draft retras</span>}
            </>
          ) : (
            <>
              <span className="cn-num cn-muted">{DASH}</span>
              {refused && <span className="cn-small">fără preț</span>}
              {lead && <span className="cn-small">fără preț automat</span>}
            </>
          )}
        </td>
        <td data-label="Împărțire">
          {refused || lead ? <span className="cn-muted">{DASH}</span> : <SplitLine split={sale.split} price={sale.price} />}
        </td>
        <td data-label="Stare">
          <StatusChip sale={sale} />
          {decidedLine && <span className="cn-small">{decidedLine}</span>}
          {sale.decision?.rule === "brand_approved" && sale.decision.customer_line && (
            <span className="cn-small">{sale.decision.customer_line}</span>
          )}
          {songRules && (
            <span className="cn-small">
              Regula piesei „{title}”: niciodată {songRules}
            </span>
          )}
          {sale.status === "pending_approval" && sale.pending_reason && <span className="cn-small">{sale.pending_reason}</span>}
          {platforms && (
            <span className="cn-small">
              {platforms.noAccount ? (
                "Brandul nu a dat contul"
              ) : (
                <>
                  Pași pe platforme: <span className="cn-num">{platforms.done}</span> din{" "}
                  <span className="cn-num">{platforms.total}</span>
                </>
              )}
            </span>
          )}
        </td>
        <td data-label="Detalii">
          <button
            type="button"
            id={`cn-open-${sale.sale_id}`}
            className="cn-btn cn-btn--small"
            aria-expanded={open}
            aria-controls={detailId}
            aria-label={`${open ? "Închide" : "Deschide"} cererea ${brand}: montajul, istoricul și decizia`}
            onClick={() => onToggle(sale.sale_id)}
          >
            {open ? "Închide" : "Deschide"}
          </button>
        </td>
      </tr>
      {open && (
        <tr className="cn-detail-row">
          <td colSpan={9}>
            <SaleDetailPanel
              id={detailId}
              sale={sale}
              source={source}
              songs={songs}
              act={act}
              onRevoke={onRevoke}
              handlers={handlers}
              gone={gone}
              assist={assist}
            />
          </td>
        </tr>
      )}
    </Fragment>
  );
}

function RightsDot({ rights }: { rights: string | null }) {
  const k = rights === "clear" ? "clear" : rights === "excluded" ? "excluded" : "check";
  return (
    <span className={`cn-status cn-rights--${k}`}>
      <span className="cn-dot" aria-hidden="true" />
      <span>{rightsLabel(rights)}</span>
    </span>
  );
}

export function CatalogueSection({
  songs,
  failed,
  onRetry,
  retrying,
  artist,
}: {
  songs: CatalogueSong[] | null;
  failed: boolean;
  onRetry: () => void;
  retrying: boolean;
  artist: string | null;
}) {
  const [query, setQuery] = useState("");
  const [all, setAll] = useState(false);
  const verified = songs ? songs.filter((s) => s.rights === "clear").length : 0;
  const matched = useMemo(() => {
    if (!songs) return null;
    const q = artistKey(query);
    return q ? songs.filter((s) => artistKey(`${s.title ?? s.song_id} ${s.artist ?? ""}`).includes(q)) : songs;
  }, [songs, query]);
  // The songs whose rights are still to check come first: they are the ones that need someone.
  const sorted = useMemo(() => {
    if (!matched) return null;
    const toCheck = (s: CatalogueSong) => s.rights !== "clear" && s.rights !== "excluded";
    return [...matched.filter(toCheck), ...matched.filter((s) => !toCheck(s))];
  }, [matched]);
  const visible = sorted ? (all ? sorted : sorted.slice(0, SONGS_FIRST)) : null;
  const n = matched?.length ?? 0;
  const waiting = songs ? songs.filter((s) => s.rights !== "clear" && s.rights !== "excluded").length : 0;

  return (
    <section className="cn-section" aria-labelledby="cn-cat-h">
      <h2 id="cn-cat-h">Drepturile pieselor</h2>
      <p className="cn-sub">
        {songs && songs.length && waiting > 0
          ? `${fmtInt(waiting)} ${plural(waiting, "piesă așteaptă", "piese așteaptă", "de piese așteaptă")} verificarea drepturilor; până atunci nu sunt oferite clienților.${artist ? ` Piesele cu ${artist}.` : ""}`
          : songs && songs.length
            ? `${fmtInt(verified)} din ${fmtInt(songs.length)} ${plural(songs.length, "piesă are", "piese au", "de piese au")} drepturile verificate${artist ? ` (piesele cu ${artist})` : ""}. Doar acestea sunt oferite clienților.`
            : "Doar piesele cu drepturile verificate sunt oferite clienților."}
      </p>
      {!songs && !failed && (
        <Notice>
          <p role="status">Încărcăm catalogul.</p>
        </Notice>
      )}
      {!songs && failed && (
        <Notice>
          <p>Catalogul nu a putut fi citit de la server.</p>
          <Retry onRetry={onRetry} retrying={retrying} />
        </Notice>
      )}
      {songs && songs.length === 0 && (
        <Notice>
          <p>
            {artist
              ? `Nicio piesă cu ${artist} în catalog.`
              : "Catalogul e gol. Piesele apar aici după ce sunt adăugate în catalog."}
          </p>
        </Notice>
      )}
      {songs && songs.length > SONGS_FIRST && (
        <div className="cn-find">
          <SearchField label="Caută o piesă" value={query} onChange={setQuery} placeholder="Titlu sau artist" />
        </div>
      )}
      {songs && songs.length > 0 && matched && n === 0 && (
        <Notice>
          <p>Nicio piesă nu se potrivește cu „{query.trim()}”.</p>
          <button type="button" className="cn-btn" onClick={() => setQuery("")}>
            Șterge căutarea
          </button>
        </Notice>
      )}
      {visible && visible.length > 0 && (
        <table className="cn-table">
          <caption className="cn-sr">Drepturile pe piese</caption>
          <thead>
            <tr>
              <th scope="col">Piesa</th>
              <th scope="col">Drepturi</th>
              <th scope="col">Nivel</th>
            </tr>
          </thead>
          <tbody>
            {visible.map((s) => (
              <tr key={s.song_id} className="cn-row">
                <td data-label="Piesa">
                  <span className="cn-strong">{s.title ?? s.song_id}</span>
                  {s.artist && <span className="cn-small">{s.artist}</span>}
                </td>
                <td data-label="Drepturi">
                  <RightsDot rights={s.rights} />
                </td>
                <td data-label="Nivel">{tierLabel(s.tier)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      {matched && n > SONGS_FIRST && (
        <div className="cn-more">
          <p className="cn-small">
            {all ? `Toate cele ${fmtInt(n)} de piese.` : `Primele ${SONGS_FIRST} din ${fmtInt(n)} ${plural(n, "piesă", "piese", "de piese")}.`}
          </p>
          <button type="button" className="cn-btn" aria-expanded={all} onClick={() => setAll((v) => !v)}>
            {all ? `Arată doar primele ${SONGS_FIRST}` : "Arată toate"}
          </button>
        </div>
      )}
    </section>
  );
}

// ---------- the page ----------

function readFlag(name: string): boolean {
  try {
    return new URLSearchParams(window.location.search).get(name) === "1";
  } catch {
    return false;
  }
}

function readMockFlag(): boolean {
  // Same switches as the shell's mock mode: ?mock=1, VITE_MOCK=1 or `vite --mode mock`.
  if (import.meta.env.VITE_MOCK === "1" || import.meta.env.MODE === "mock") return true;
  return readFlag("mock");
}

export default function Console() {
  const mock = useMemo(readMockFlag, []);
  const source = useMemo<Source>(
    () => (mock ? createMockSource({ failWrites: readFlag("mockfail") }) : apiSource),
    [mock],
  );
  const { sales, pending, leads, summary, catalogue, lastOk, retry, retrying, refresh } = useConsoleData(source);
  const { fresh, announce } = useNewRows(sales.data);
  const { acts, run, send, cancel, apply, gone, note } = useSaleActions(source, refresh);
  const assist = useAssist(source);

  // The artist filter lives in the address (?artist=INNA), so a reload or a shared link keeps it. The stage
  // (?stage=1) never filters.
  const [params, setParams] = useSearchParams();
  const stage = params.get("stage") === "1";
  const artist = stage ? null : params.get("artist")?.trim() || null;
  const setArtist = useCallback(
    (a: string | null) => {
      setParams(
        (p) => {
          const next = new URLSearchParams(p);
          if (a) next.set("artist", a);
          else next.delete("artist");
          return next;
        },
        { replace: true },
      );
    },
    [setParams],
  );

  const songs = useMemo(() => new Map((catalogue.data ?? []).map((s) => [s.song_id, s] as const)), [catalogue.data]);
  const artists = useMemo(() => catalogueArtists(catalogue.data ?? []), [catalogue.data]);
  const forArtist = useCallback(
    (list: Sale[] | null) => (list && artist ? list.filter((s) => creditsInclude(saleCredit(s, songs), artist)) : list),
    [artist, songs],
  );

  const live = useMemo(() => apply(sales.data), [apply, sales.data]);
  const mine = useMemo(() => forArtist(live), [forArtist, live]);
  const queue = useMemo(
    () => forArtist(apply(pending.data))?.filter((s) => s.status === "pending_approval" && !gone.has(s.sale_id)) ?? null,
    [forArtist, apply, pending.data, gone],
  );
  const bigOnes = useMemo(
    () => forArtist(apply(leads.data))?.filter((s) => s.status === "lead") ?? null,
    [forArtist, apply, leads.data],
  );
  const mySongs = useMemo(
    () => (catalogue.data ? (artist ? catalogue.data.filter((s) => creditsInclude(s.artist, artist)) : catalogue.data) : null),
    [catalogue.data, artist],
  );
  const cut = (sales.data?.length ?? 0) >= SALES_LIMIT;

  // Customer kinds since the start: the server's count for the label; an artist's view counts the rows it has.
  const kinds = useMemo(() => {
    const api = summary.data?.byKind;
    if (!artist && api && Object.keys(api).length) return { counts: api, cut: false };
    return mine ? { counts: countKinds(mine), cut } : null;
  }, [artist, summary.data, mine, cut]);

  // A decision carries the song's credit, so its confirmation can name whose songs a remembered brand covers.
  const handlers = useMemo<DecideHandlers>(() => {
    const credited = (s: Sale): Sale => (s.artist ? s : { ...s, artist: saleCredit(s, songs) });
    return {
      onDecide: (s, kind, remember) => run(credited(s), kind, remember),
      onCancel: cancel,
      onResend: (s, kind, remember) => send(credited(s), kind, remember),
    };
  }, [run, cancel, send, songs]);
  const revoke = useCallback((s: Sale) => run(s, "revoke"), [run]);

  // "Arată cererea" in "Tocmai acum": a waiting request or a big campaign is a card above; everything else is a
  // row of the list, which opens.
  const reduced = useReducedMotion();
  const [reveal, setReveal] = useState<{ id: string; key: number } | null>(null);
  const revealSale = useCallback(
    (s: Sale) => {
      const card =
        s.status === "pending_approval" || s.status === "lead" ? document.getElementById(`cn-card-${s.sale_id}`) : null;
      if (card) {
        card.scrollIntoView({ block: "center", behavior: reduced ? "auto" : "smooth" });
        card.focus({ preventScroll: true });
        card.classList.remove("cn-card--found");
        void card.offsetWidth;
        card.classList.add("cn-card--found");
        window.setTimeout(() => card.classList.remove("cn-card--found"), 1600);
        return;
      }
      setReveal({ id: s.sale_id, key: Date.now() });
    },
    [reduced],
  );

  const nothingYet = !sales.data && !pending.data && !summary.data && !catalogue.data;
  const allFailed = sales.failed && pending.failed && summary.failed;
  const otherScreen = (path: string) => (mock ? `${path}?mock=1` : path);

  return (
    <main className={`cn${stage ? " cn--stage" : ""}`}>
      {stage ? (
        <h1 className="cn-sr">Consola casei de discuri</h1>
      ) : (
        <header className="cn-head">
          {/* The way to the other console is the same quiet link the artist's page has, top right. */}
          <div className="cn-top">
            <Link className="ac-out" to={mock ? "/console/artist?mock=1" : "/console/artist"}>
              Consola artistului
            </Link>
          </div>
          <div className="cn-head__title">
            <h1>Consola casei de discuri</h1>
            <p className="cn-sub">
              {artist
                ? `Filtrată după ${artist}: cererile, acordurile și campaniile mari pentru piesele unde apare.`
                : "Ce așteaptă acordul, ce drafturi s-au emis, cum se împarte fiecare preț și ce au refuzat regulile artiștilor."}
            </p>
          </div>
          <div className="cn-head__tools">
            <ArtistPicker artists={artists} value={artist} onChange={setArtist} loading={!catalogue.data && !catalogue.failed} />
            {/* No "Live" line while all is well (as the artist's console): a line only in test mode or without the
                server. */}
            {(mock || allFailed) && (
              <p className="cn-live">
                <span className="cn-dot cn-dot--off" aria-hidden="true" />
                {mock ? "Mod de test: datele nu vin de la server" : "Fără legătură cu serverul. Încercăm din nou."}
              </p>
            )}
          </div>
        </header>
      )}

      <p className="cn-sr" aria-live="polite">
        {announce}
      </p>
      <p className="cn-sr" aria-live="polite">
        {note ? noteText(note) : ""}
      </p>

      {allFailed && nothingYet ? (
        <section className="cn-down" aria-labelledby="cn-down-h">
          <h2 id="cn-down-h">Consola nu ajunge la server</h2>
          <p>
            Nu primim cererile și catalogul. Verifică dacă serverul rulează pe laptop. Încercăm singuri din nou.
          </p>
          <Retry onRetry={retry} retrying={retrying} />
        </section>
      ) : (
        <>
          {allFailed && (
            <div className="cn-banner" role="status">
              <p>
                <span className="cn-strong">Consola nu ajunge la server.</span>{" "}
                {lastOk ? `Datele de mai jos sunt de la ${fmtTime(lastOk.toISOString())}.` : ""}
              </p>
              <Retry onRetry={retry} retrying={retrying} />
            </div>
          )}

          <NowStrip sales={mine} songs={songs} onReveal={revealSale} />

          <QueueSection
            items={queue}
            loading={!pending.data && !pending.failed}
            failed={pending.failed}
            stale={pending.failed && !!pending.data}
            onRetry={retry}
            retrying={retrying}
            songs={songs}
            acts={acts}
            handlers={handlers}
            note={note}
            artist={artist}
            stage={stage}
            assist={assist}
          />

          <LeadsSection
            items={bigOnes}
            loading={!leads.data && !leads.failed}
            failed={leads.failed}
            onRetry={retry}
            retrying={retrying}
            songs={songs}
            artist={artist}
            assist={assist}
          />

          {!stage && <TodaySection artist={artist} />}

          <SalesSection
            sales={mine}
            cut={cut}
            failed={sales.failed}
            songs={songs}
            fresh={fresh}
            onRetry={retry}
            retrying={retrying}
            source={source}
            acts={acts}
            onRevoke={revoke}
            handlers={handlers}
            gone={gone}
            artist={artist}
            assist={assist}
            reveal={reveal}
          />

          {!stage && (
            <>
              <KindsSection
                counts={kinds?.counts ?? null}
                cut={kinds?.cut ?? false}
                loading={!kinds && !summary.failed && !sales.failed}
                artist={artist}
              />

              <DemandSection artist={artist} />

              <RulesSection artist={artist} />
              <BrandsSection artist={artist} />

              <CatalogueSection
                songs={mySongs}
                failed={catalogue.failed}
                onRetry={retry}
                retrying={retrying}
                artist={artist}
              />
              <CatalogueTagsSection artist={artist} />

              <FindSongSection artist={artist} />
            </>
          )}
        </>
      )}

      {!stage && (
        <footer className="cn-foot">
          <p>
            Pentru echipă:{" "}
            <a className="cn-foot__link" href={otherScreen("/stage")} target="_blank" rel="noopener noreferrer">
              Scenă <NewTabIcon />
              <span className="cn-sr"> (se deschide într-o filă nouă)</span>
            </a>
            ,{" "}
            <a className="cn-foot__link" href={otherScreen("/launcher")} target="_blank" rel="noopener noreferrer">
              Lansator <NewTabIcon />
              <span className="cn-sr"> (se deschide într-o filă nouă)</span>
            </a>
          </p>
        </footer>
      )}
    </main>
  );
}
