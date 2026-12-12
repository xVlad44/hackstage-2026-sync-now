// The label's console: the requests waiting for agreement, today's figures, the live list of licence requests
// (each opens to its clip and trail), the big campaigns prepared for the partnerships team, demand, the artists'
// rules and brands, rights readiness and the song finder. Polls the API every two seconds (CONTRACTS decision 6,
// no websockets). ?mock=1 swaps in built-in example data so the screen can be judged without the API
// (?mock=1&mockfail=1 also makes every write fail, to judge the error state). ?artist=<name> opens one artist's view.

import { Fragment, useCallback, useEffect, useMemo, useRef, useState } from "react";
import type { MouseEvent } from "react";
import { Link, useSearchParams } from "react-router-dom";
import "./console.css";
import "./artist.css";
import {
  apiSource,
  catalogueArtists,
  createMockSource,
  creditsInclude,
  deriveSummary,
  mergeSummary,
  saleCredit,
  CUSTOMER_KINDS,
} from "./data";
import type { CatalogueSong, Money, Sale, Source, Split, Summary } from "./data";
import {
  DASH,
  categoryLabel,
  fmtInt,
  fmtMoney,
  fmtPct,
  fmtTime,
  kindLabel,
  kindPlural,
  plural,
  refusalText,
  rightsLabel,
  statusText,
  tierLabel,
} from "./words";
import { useSaleActions } from "./requests/actions";
import type { ActDone, ActKind, ActState } from "./requests/actions";
import { ArtistPicker } from "./requests/ArtistView";
import { SaleDetailPanel } from "./requests/Detail";
import { describeUse, saleCategory, songArtist, songTitle } from "./requests/describe";
import { LeadsSection } from "./requests/Leads";
import { QueueSection } from "./requests/Queue";
import { NewTabIcon, Notice, Retry, StatusChip } from "./requests/ui";
import TodaySection from "./sections/TodaySection";
import DemandSection from "./sections/DemandSection";
import RulesSection from "./sections/RulesSection";
import BrandsSection from "./sections/BrandsSection";
import CatalogueTagsSection from "./sections/CatalogueTagsSection";
import FindSongSection from "./sections/FindSongSection";

const POLL_MS = 2000;
const NEW_MS = 6000;

// ---------- polling ----------

interface Res<T> {
  data: T | null;
  failed: boolean; // the last attempt failed
}

const empty = <T,>(): Res<T> => ({ data: null, failed: false });

function useConsoleData(source: Source) {
  const [sales, setSales] = useState<Res<Sale[]>>(empty);
  const [summary, setSummary] = useState<Res<Summary>>(empty);
  const [catalogue, setCatalogue] = useState<Res<CatalogueSong[]>>(empty);
  const [lastOk, setLastOk] = useState<Date | null>(null);
  const [attempt, setAttempt] = useState(0);
  const [retrying, setRetrying] = useState(false);

  useEffect(() => {
    let alive = true;
    let timer: number | undefined;
    const loop = async () => {
      const [a, b, c] = await Promise.allSettled([source.sales(), source.summary(), source.catalogue()]);
      if (!alive) return;
      setSales((p) => (a.status === "fulfilled" ? { data: a.value, failed: false } : { ...p, failed: true }));
      setSummary((p) => (b.status === "fulfilled" ? { data: b.value, failed: false } : { ...p, failed: true }));
      setCatalogue((p) => (c.status === "fulfilled" ? { data: c.value, failed: false } : { ...p, failed: true }));
      if (a.status === "fulfilled" || b.status === "fulfilled" || c.status === "fulfilled") setLastOk(new Date());
      setRetrying(false);
      timer = window.setTimeout(loop, POLL_MS);
    };
    void loop();
    return () => {
      alive = false;
      window.clearTimeout(timer);
    };
  }, [source, attempt]);

  const retry = () => {
    setRetrying(true);
    setAttempt((n) => n + 1);
  };

  return { sales, summary, catalogue, lastOk, retry, retrying };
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
    const first = added[0];
    if (first) {
      setAnnounce(
        `Cerere nouă: ${first.customer_name ?? "client"}, ${first.status === "refused" ? refusalText(first.refusal_reason) : statusText(first.status)}`,
      );
    }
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

const SPLIT_PARTS: { key: keyof Split; name: string }[] = [
  { key: "master", name: "master" },
  { key: "composition", name: "compoziție" },
  { key: "artist", name: "artist" },
];

function SplitLegend() {
  return (
    <ul className="cn-legend" aria-label="Legendă împărțire">
      {SPLIT_PARTS.map((p) => (
        <li key={p.key}>
          <span className={`cn-swatch cn-swatch--${p.key}`} aria-hidden="true" />
          {p.name}
        </li>
      ))}
    </ul>
  );
}

function SplitCell({ split, price }: { split: Split | null; price: Money | null }) {
  if (!split) return <span className="cn-muted">{DASH}</span>;
  const amounts = SPLIT_PARTS.map((p) => {
    const share = split[p.key];
    return `${p.name} ${fmtPct(share)}${price ? `, ${fmtMoney(price.amount * share, price.currency)} exemplu` : ""}`;
  }).join("; ");
  return (
    <div className="cn-split" title={amounts}>
      <div className="cn-split__bar" aria-hidden="true">
        {SPLIT_PARTS.filter((p) => split[p.key] > 0).map((p) => (
          <span key={p.key} className={`cn-split__seg cn-swatch--${p.key}`} style={{ flexGrow: split[p.key] }} />
        ))}
      </div>
      <div className="cn-split__vals" aria-hidden="true">
        {SPLIT_PARTS.map((p) => (
          <span key={p.key}>
            {p.name} <span className="cn-num">{fmtPct(split[p.key])}</span>
          </span>
        ))}
      </div>
      <span className="cn-sr">Împărțire: {amounts}</span>
    </div>
  );
}

// ---------- sections ----------

export function Figures({ summary, loading }: { summary: Summary | null; loading: boolean }) {
  if (loading) {
    return (
      <Notice glass>
        <p role="status">Încărcăm cifrele de azi.</p>
      </Notice>
    );
  }
  const s = summary;
  const issued = s?.issuedToday ?? null;
  const requests = s?.requestsToday ?? null;
  const refused = s?.refused ?? null;
  const total = s?.exampleTotal ?? null;
  const byKind = s?.byKind ?? null;
  const kindSum = byKind ? CUSTOMER_KINDS.reduce((a, k) => a + (byKind[k] ?? 0), 0) : 0;
  const ofRequests = requests !== null ? `, din ${fmtInt(requests)} ${plural(requests, "cerere", "cereri", "de cereri")} azi` : " azi";

  return (
    <div className="cn-figures">
      <div className="cn-tile">
        <p className="cn-tile__label">Licențe emise azi</p>
        <p className="cn-tile__value">{fmtInt(issued)}</p>
        <p className="cn-tile__unit">
          {issued === null ? "drafturi de licență" : plural(issued, "draft de licență", "drafturi de licență", "de drafturi de licență")}
          {ofRequests}
        </p>
      </div>
      <div className="cn-tile">
        <p className="cn-tile__label">Total exemplu azi</p>
        <p className="cn-tile__value">
          {total ? fmtMoney(total.amount, total.currency) : DASH} <span className="cn-tag">exemplu</span>
        </p>
        <p className="cn-tile__unit">
          suma prețurilor exemplu din licențele emise{issued !== null ? ` (${fmtInt(issued)})` : ""}, nu bani încasați
        </p>
      </div>
      <div className="cn-tile">
        <p className="cn-tile__label">Refuzate de regulile artiștilor</p>
        <p className="cn-tile__value">{fmtInt(refused)}</p>
        <p className="cn-tile__unit">
          {refused === null ? "cereri" : plural(refused, "cerere", "cereri", "de cereri")}
          {requests !== null ? `, din ${fmtInt(requests)} azi` : " azi"}
        </p>
      </div>
      <div className="cn-tile">
        <p className="cn-tile__label">Cereri după tipul clientului</p>
        {byKind ? (
          <ul className="cn-kinds">
            {CUSTOMER_KINDS.map((k) => {
              const n = byKind[k] ?? null;
              const share = n !== null && kindSum > 0 ? n / kindSum : 0;
              return (
                <li key={k} className="cn-kind" title={n !== null && kindSum > 0 ? `${fmtPct(share)} din cererile de azi` : undefined}>
                  <span className="cn-kind__name">{kindPlural(k)}</span>
                  <span className="cn-kind__n cn-num">
                    {fmtInt(n)} <span className="cn-muted">{n === null ? "cereri" : plural(n, "cerere", "cereri", "de cereri")}</span>
                  </span>
                  <span className="cn-kind__track" aria-hidden="true">
                    {share > 0 && <span className="cn-kind__bar" style={{ width: `${share * 100}%` }} />}
                  </span>
                </li>
              );
            })}
          </ul>
        ) : (
          <p className="cn-tile__unit">{DASH} cereri, serverul nu a trimis împărțirea pe tipuri</p>
        )}
      </div>
    </div>
  );
}

export function SalesSection({
  sales,
  failed,
  songs,
  fresh,
  onRetry,
  retrying,
  source,
  acts,
  onRevoke,
  artist,
}: {
  sales: Sale[] | null;
  failed: boolean;
  songs: Map<string, CatalogueSong>;
  fresh: Set<string>;
  onRetry: () => void;
  retrying: boolean;
  source: Source;
  acts: Record<string, ActState>;
  onRevoke: (sale: Sale) => void;
  artist: string | null;
}) {
  const [open, setOpen] = useState<Set<string>>(() => new Set());
  const toggle = useCallback((id: string) => {
    setOpen((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  }, []);

  return (
    <section className="cn-section" aria-labelledby="cn-sales-h">
      <div className="cn-section__head">
        <div>
          <h2 id="cn-sales-h">Licențe, live</h2>
          <p className="cn-sub">
            Cele mai noi sus.{" "}
            {sales ? `${fmtInt(sales.length)} ${plural(sales.length, "cerere", "cereri", "de cereri")} în listă${artist ? `, pentru piesele cu ${artist}` : ""}. ` : ""}
            Deschide un rând pentru clip și istoric. Fiecare preț e un exemplu, fiecare licență e un draft.
          </p>
        </div>
        <SplitLegend />
      </div>

      {failed && sales && (
        <Notice>
          <p>Lista nu s-a actualizat la ultima încercare. Rândurile de mai jos sunt ultimele primite.</p>
        </Notice>
      )}

      {!sales && !failed && (
        <Notice>
          <p role="status">Încărcăm vânzările de la server.</p>
        </Notice>
      )}

      {!sales && failed && (
        <Notice>
          <p>Lista de vânzări nu a putut fi citită de la server.</p>
          <Retry onRetry={onRetry} retrying={retrying} />
        </Notice>
      )}

      {sales && sales.length === 0 && (
        <Notice>
          <p>
            {artist
              ? `Nicio cerere încă pentru piesele cu ${artist}.`
              : "Nicio licență încă. Prima apare aici când cineva cere una."}
          </p>
        </Notice>
      )}

      {sales && sales.length > 0 && (
        <table className="cn-table cn-table--sales">
          <caption className="cn-sr">Cererile de licență, cele mai noi primele. Fiecare rând se deschide.</caption>
          <thead>
            <tr>
              <th scope="col">Ora</th>
              <th scope="col">Client</th>
              <th scope="col">Categorie</th>
              <th scope="col">Piesa</th>
              <th scope="col">Utilizare</th>
              <th scope="col" className="cn-r">Preț exemplu</th>
              <th scope="col">Împărțire</th>
              <th scope="col">Stare</th>
              <th scope="col">Detalii</th>
            </tr>
          </thead>
          <tbody>
            {sales.map((s) => (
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
              />
            ))}
          </tbody>
        </table>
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
}: {
  sale: Sale;
  isNew: boolean;
  songs: Map<string, CatalogueSong>;
  open: boolean;
  onToggle: (id: string) => void;
  source: Source;
  act: ActState | null;
  onRevoke: (sale: Sale) => void;
}) {
  const use = describeUse(sale);
  const title = songTitle(sale, songs);
  const credit = songArtist(sale, songs);
  const refused = sale.status === "refused";
  const lead = sale.status === "lead";
  const revoked = sale.status === "revoked";
  const song = sale.song_id ? songs.get(sale.song_id) : undefined;
  const songRules = song?.refused_categories?.length ? song.refused_categories.map(categoryLabel).join(", ") : null;
  const detailId = `cn-detail-${sale.sale_id}`;
  const brand = sale.customer_name ?? DASH;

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
        <td data-label="Ora">
          <span className="cn-num">{fmtTime(sale.created_at)}</span>
          {isNew && (
            <span className="cn-new">
              <span className="cn-dot" aria-hidden="true" />
              nou
            </span>
          )}
          {sale.licence_id && <span className="cn-id cn-num">{sale.licence_id}</span>}
        </td>
        <td data-label="Client">
          <span className="cn-strong">{brand}</span>
          <span className="cn-small">
            {kindLabel(sale.customer_kind)}
            {sale.seed ? " · rând de exemplu" : ""}
          </span>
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
        <td data-label="Preț exemplu" className="cn-r">
          {sale.price && !refused && !lead ? (
            <>
              <span className="cn-num">{fmtMoney(sale.price.amount, sale.price.currency)}</span>
              <span className="cn-small">{revoked ? "exemplu, draft retras" : "exemplu"}</span>
            </>
          ) : (
            <>
              <span className="cn-num">{DASH}</span>
              {refused && <span className="cn-small">fără preț, refuzat</span>}
              {lead && <span className="cn-small">fără preț automat, pentru echipa de parteneriate</span>}
            </>
          )}
        </td>
        <td data-label="Împărțire">
          {refused || lead ? <span className="cn-muted">{DASH}</span> : <SplitCell split={sale.split} price={sale.price} />}
        </td>
        <td data-label="Stare">
          <StatusChip sale={sale} />
          {refused && songRules && (
            <span className="cn-small">
              Regula pentru {title}: fără {songRules}
            </span>
          )}
          {sale.status === "pending_approval" && sale.pending_reason && <span className="cn-small">{sale.pending_reason}</span>}
        </td>
        <td data-label="Detalii">
          <button
            type="button"
            className="cn-btn cn-btn--small"
            aria-expanded={open}
            aria-controls={detailId}
            aria-label={`${open ? "Închide" : "Deschide"} cererea ${brand}: clipul și istoricul`}
            onClick={() => onToggle(sale.sale_id)}
          >
            {open ? "Închide" : "Deschide"}
          </button>
        </td>
      </tr>
      {open && (
        <tr className="cn-detail-row">
          <td colSpan={9}>
            <SaleDetailPanel id={detailId} sale={sale} source={source} songs={songs} act={act} onRevoke={onRevoke} />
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
  summary,
  onRetry,
  retrying,
  artist,
}: {
  songs: CatalogueSong[] | null;
  failed: boolean;
  summary: Summary | null;
  onRetry: () => void;
  retrying: boolean;
  artist: string | null;
}) {
  const clear = songs ? songs.filter((s) => s.rights === "clear").length : 0;
  return (
    <section className="cn-section" aria-labelledby="cn-cat-h">
      <h2 id="cn-cat-h">Gata de licențiat?</h2>
      <p className="cn-sub">
        {songs && songs.length
          ? `${fmtInt(clear)} din ${fmtInt(songs.length)} ${plural(songs.length, "piesă are", "piese au", "de piese au")} drepturile clare${artist ? ` (piesele cu ${artist})` : ""}. Doar acestea sunt oferite clienților. Stare exemplu, pentru demo.`
          : "Doar piesele cu drepturile clare sunt oferite clienților. Stare exemplu, pentru demo."}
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
      {songs && songs.length > 0 && (
        <table className="cn-table">
          <caption className="cn-sr">Pregătirea drepturilor pe piese</caption>
          <thead>
            <tr>
              <th scope="col">Piesa</th>
              <th scope="col">Drepturi</th>
              <th scope="col">Nivel</th>
              <th scope="col" className="cn-r">Tempo</th>
              <th scope="col" className="cn-r">Licențe azi</th>
            </tr>
          </thead>
          <tbody>
            {songs.map((s) => {
              const bySong = summary?.bySong ?? null;
              const c = bySong?.[s.song_id];
              const issued = c ? c.issued ?? c.total : bySong ? 0 : null;
              return (
                <tr key={s.song_id} className="cn-row">
                  <td data-label="Piesa">
                    <span className="cn-strong">{s.title ?? s.song_id}</span>
                    {s.artist && <span className="cn-small">{s.artist}</span>}
                    <span className="cn-id cn-num">{s.song_id}</span>
                  </td>
                  <td data-label="Drepturi">
                    <RightsDot rights={s.rights} />
                  </td>
                  <td data-label="Nivel">{tierLabel(s.tier)}</td>
                  <td data-label="Tempo" className="cn-r">
                    <span className="cn-num">{s.tempo_bpm !== null ? `${fmtInt(s.tempo_bpm)} BPM` : DASH}</span>
                  </td>
                  <td data-label="Licențe azi" className="cn-r">
                    <span className="cn-num">{fmtInt(issued)}</span>
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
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

function actionAnnouncement(kind: ActKind, before: Sale, after: Sale): string {
  const brand = before.customer_name ?? "cererea";
  if (kind === "approve") return `Aprobată: ${brand}.${after.licence_id ? ` Draft ${after.licence_id} emis.` : ""}`;
  if (kind === "refuse") return `Refuzată: ${brand}.`;
  return `Draftul ${after.licence_id ?? before.licence_id ?? ""} pentru ${brand} a fost retras.`;
}

export default function Console() {
  const mock = useMemo(readMockFlag, []);
  const source = useMemo<Source>(
    () => (mock ? createMockSource({ failWrites: readFlag("mockfail") }) : apiSource),
    [mock],
  );
  const { sales, summary, catalogue, lastOk, retry, retrying } = useConsoleData(source);
  const { fresh, announce } = useNewRows(sales.data);
  const { sales: live, acts, run, done } = useSaleActions(source, sales.data);

  // The artist view lives in the address (?artist=INNA), so a reload or a shared link keeps it.
  const [params, setParams] = useSearchParams();
  const artist = params.get("artist")?.trim() || null;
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

  const mine = useMemo(
    () => (live ? (artist ? live.filter((s) => creditsInclude(saleCredit(s, songs), artist)) : live) : null),
    [live, artist, songs],
  );
  const queue = useMemo(() => mine?.filter((s) => s.status === "pending_approval") ?? null, [mine]);
  const leads = useMemo(() => mine?.filter((s) => s.status === "lead") ?? null, [mine]);
  const mySongs = useMemo(
    () => (catalogue.data ? (artist ? catalogue.data.filter((s) => creditsInclude(s.artist, artist)) : catalogue.data) : null),
    [catalogue.data, artist],
  );

  // The label's figures come from /api/summary with the list filling gaps; an artist's view counts its own rows.
  const merged = useMemo(() => {
    if (artist) return mine ? deriveSummary(mine) : null;
    return mergeSummary(summary.data, live ? deriveSummary(live) : null);
  }, [artist, mine, summary.data, live]);

  const [actionNote, setActionNote] = useState("");
  const [lastDecision, setLastDecision] = useState<ActDone | null>(null);
  useEffect(() => {
    if (!done) return;
    setActionNote(actionAnnouncement(done.kind, done.before, done.after));
    if (done.kind !== "revoke") setLastDecision(done);
  }, [done]);

  const decide = useCallback((s: Sale, kind: "approve" | "refuse", remember: boolean) => run(s, kind, remember), [run]);
  const revoke = useCallback((s: Sale) => run(s, "revoke"), [run]);

  const nothingYet = !sales.data && !summary.data && !catalogue.data;
  const allFailed = sales.failed && summary.failed && catalogue.failed;
  const listLoading = !sales.data && !sales.failed;
  const otherScreen = (path: string) => (mock ? `${path}?mock=1` : path);

  return (
    <main className="cn">
      <header className="cn-head">
        <div className="cn-head__title">
          <nav className="ac-tabs" aria-label="Consola">
            <Link className="ac-tab" to={mock ? "/console/artist?mock=1" : "/console/artist"}>
              Consola artistului
            </Link>
            <span className="ac-tab is-on" aria-current="page">
              Licențe, live
            </span>
          </nav>
          <h1>Consola casei de discuri</h1>
          <p className="cn-sub">
            {artist
              ? `Vederea pentru ${artist}: cererile, coada de acord și campaniile mari pentru piesele unde apare.`
              : "Ce așteaptă acordul, ce s-a licențiat azi, cum se împarte fiecare preț exemplu și ce au refuzat regulile artiștilor."}
          </p>
        </div>
        <div className="cn-head__tools">
          <ArtistPicker artists={artists} value={artist} onChange={setArtist} loading={!catalogue.data && !catalogue.failed} />
          <nav className="cn-links" aria-label="Alte ecrane">
            <a className="cn-btn cn-link" href={otherScreen("/stage")} target="_blank" rel="noopener noreferrer">
              Scenă <NewTabIcon />
              <span className="cn-sr"> (se deschide într-o filă nouă)</span>
            </a>
            <a className="cn-btn cn-link" href={otherScreen("/launcher")} target="_blank" rel="noopener noreferrer">
              Lansator <NewTabIcon />
              <span className="cn-sr"> (se deschide într-o filă nouă)</span>
            </a>
          </nav>
          <p className="cn-live" aria-live="off">
            <span className={`cn-dot${allFailed ? " cn-dot--off" : ""}`} aria-hidden="true" />
            {mock
              ? "Date de exemplu, nu de la server"
              : allFailed
                ? "Fără legătură cu serverul"
                : lastOk
                  ? `Live, actualizat la ${fmtTime(lastOk.toISOString())}`
                  : "Ne conectăm la server"}
            <span className="cn-small">se reîmprospătează la fiecare 2 secunde</span>
          </p>
        </div>
      </header>

      <p className="cn-sr" aria-live="polite">
        {announce}
      </p>
      <p className="cn-sr" aria-live="polite">
        {actionNote}
      </p>

      {allFailed && nothingYet ? (
        <section className="cn-down" aria-labelledby="cn-down-h">
          <h2 id="cn-down-h">Consola nu ajunge la server</h2>
          <p>
            Nu primim vânzările, cifrele și catalogul. Verifică dacă API-ul rulează pe laptopul de demo. Încercăm singuri din nou la
            fiecare 2 secunde.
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

          <QueueSection
            items={queue}
            loading={listLoading}
            failed={sales.failed}
            stale={sales.failed && !!sales.data}
            onRetry={retry}
            retrying={retrying}
            songs={songs}
            acts={acts}
            onDecide={decide}
            done={lastDecision}
            artist={artist}
          />

          <section className="cn-today" aria-label="Cifrele de azi">
            {artist && <p className="cn-small">Cifrele de mai jos: doar cererile pentru piesele cu {artist}, numărate din listă.</p>}
            <Figures summary={merged} loading={!merged && !summary.failed && !sales.failed} />
          </section>
          <TodaySection artist={artist} />

          <SalesSection
            sales={mine}
            failed={sales.failed}
            songs={songs}
            fresh={fresh}
            onRetry={retry}
            retrying={retrying}
            source={source}
            acts={acts}
            onRevoke={revoke}
            artist={artist}
          />

          <LeadsSection
            items={leads}
            loading={listLoading}
            failed={sales.failed}
            onRetry={retry}
            retrying={retrying}
            songs={songs}
            artist={artist}
          />

          <DemandSection artist={artist} />

          <RulesSection artist={artist} />
          <BrandsSection artist={artist} />

          <CatalogueSection
            songs={mySongs}
            failed={catalogue.failed}
            summary={merged}
            onRetry={retry}
            retrying={retrying}
            artist={artist}
          />
          <CatalogueTagsSection artist={artist} />

          <FindSongSection artist={artist} />
        </>
      )}
    </main>
  );
}
