// The label's console: today's figures, the live list of licence requests, rights readiness and
// the artists' rules. Polls the API every two seconds (CONTRACTS decision 6, no websockets).
// ?mock=1 swaps in built-in example data so the screen can be judged without the API.

import { useEffect, useMemo, useRef, useState } from "react";
import type { ReactNode } from "react";
import { Link } from "react-router-dom";
import "./console.css";
import "./artist.css";
import { apiSource, createMockSource, deriveSummary, mergeSummary, CUSTOMER_KINDS } from "./data";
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
  monthsLabel,
  platformLabel,
  plural,
  refusalText,
  rightsLabel,
  territoryLabel,
  tierLabel,
  videosLabel,
} from "./words";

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

function statusText(status: string | null): string {
  if (status === "draft_issued") return "Draft emis";
  if (status === "pending_approval") return "Așteaptă aprobare";
  if (status === "refused") return "Refuzat";
  return status ?? DASH;
}

function StatusChip({ sale }: { sale: Sale }) {
  const kind = sale.status === "refused" ? "refused" : sale.status === "draft_issued" ? "issued" : "pending";
  const text = sale.status === "refused" ? refusalText(sale.refusal_reason) : statusText(sale.status);
  return (
    <span className={`cn-status cn-status--${kind}`}>
      <span className="cn-dot" aria-hidden="true" />
      <span>{text}</span>
    </span>
  );
}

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

function describeUse(sale: Sale): { main: string; detail: string } {
  const u = sale.use;
  if (!u) return { main: DASH, detail: "" };
  const main = u.platforms.length ? u.platforms.map(platformLabel).join(", ") : DASH;
  const bits = [
    u.paid === null ? null : u.paid ? "plătit" : "organic",
    territoryLabel(u.territory),
    videosLabel(u.videos),
    monthsLabel(u.months),
  ].filter((b): b is string => !!b);
  return { main, detail: bits.join(" · ") };
}

function Retry({ onRetry, retrying, label = "Încearcă din nou" }: { onRetry: () => void; retrying: boolean; label?: string }) {
  return (
    <button type="button" className="cn-btn" onClick={onRetry} disabled={retrying}>
      {retrying ? "Încercăm din nou" : label}
    </button>
  );
}

function Notice({ children }: { children: ReactNode }) {
  return <div className="cn-notice">{children}</div>;
}

// ---------- sections ----------

export function Figures({ summary, loading }: { summary: Summary | null; loading: boolean }) {
  if (loading) {
    return <Notice><p>Încărcăm cifrele de azi.</p></Notice>;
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
  res,
  titles,
  rules,
  fresh,
  onRetry,
  retrying,
}: {
  res: Res<Sale[]>;
  titles: Map<string, string>;
  rules: Map<string, CatalogueSong>;
  fresh: Set<string>;
  onRetry: () => void;
  retrying: boolean;
}) {
  const sales = res.data;
  return (
    <section className="cn-section" aria-labelledby="cn-sales-h">
      <div className="cn-section__head">
        <div>
          <h2 id="cn-sales-h">Licențe, live</h2>
          <p className="cn-sub">
            Cele mai noi sus.{" "}
            {sales ? `${fmtInt(sales.length)} ${plural(sales.length, "cerere", "cereri", "de cereri")} în listă. ` : ""}
            Fiecare preț e un exemplu, fiecare licență e un draft.
          </p>
        </div>
        <SplitLegend />
      </div>

      {res.failed && sales && (
        <Notice>
          <p>Lista nu s-a actualizat la ultima încercare. Rândurile de mai jos sunt ultimele primite.</p>
        </Notice>
      )}

      {!sales && !res.failed && <Notice><p>Încărcăm vânzările de la server.</p></Notice>}

      {!sales && res.failed && (
        <Notice>
          <p>Lista de vânzări nu a putut fi citită de la server.</p>
          <Retry onRetry={onRetry} retrying={retrying} />
        </Notice>
      )}

      {sales && sales.length === 0 && (
        <Notice><p>Nicio licență încă. Prima apare aici când cineva cere una.</p></Notice>
      )}

      {sales && sales.length > 0 && (
        <table className="cn-table cn-table--sales">
          <caption className="cn-sr">Cererile de licență, cele mai noi primele</caption>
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
            </tr>
          </thead>
          <tbody>
            {sales.map((s) => (
              <SaleRow key={s.sale_id} sale={s} isNew={fresh.has(s.sale_id)} titles={titles} rules={rules} />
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
  titles,
  rules,
}: {
  sale: Sale;
  isNew: boolean;
  titles: Map<string, string>;
  rules: Map<string, CatalogueSong>;
}) {
  const use = describeUse(sale);
  const title = sale.song_title ?? (sale.song_id ? titles.get(sale.song_id) ?? sale.song_id : DASH);
  const refused = sale.status === "refused";
  const song = sale.song_id ? rules.get(sale.song_id) : undefined;
  const songRules = song?.refused_categories?.length ? song.refused_categories.map(categoryLabel).join(", ") : null;
  return (
    <tr className={`cn-row${isNew ? " cn-row--new" : ""}${refused ? " cn-row--refused" : ""}`}>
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
        <span className="cn-strong">{sale.customer_name ?? DASH}</span>
        <span className="cn-small">{kindLabel(sale.customer_kind)}</span>
      </td>
      <td data-label="Categorie">{categoryLabel(sale.category)}</td>
      <td data-label="Piesa">{title}</td>
      <td data-label="Utilizare">
        {use.main}
        {use.detail && <span className="cn-small">{use.detail}</span>}
      </td>
      <td data-label="Preț exemplu" className="cn-r">
        {sale.price && !refused ? (
          <>
            <span className="cn-num">{fmtMoney(sale.price.amount, sale.price.currency)}</span>
            <span className="cn-small">exemplu</span>
          </>
        ) : (
          <>
            <span className="cn-num">{DASH}</span>
            {refused && <span className="cn-small">fără preț, refuzat</span>}
          </>
        )}
      </td>
      <td data-label="Împărțire">
        {refused ? <span className="cn-muted">{DASH}</span> : <SplitCell split={sale.split} price={sale.price} />}
      </td>
      <td data-label="Stare">
        <StatusChip sale={sale} />
        {refused && songRules && (
          <span className="cn-small">
            Regula pentru {title}: fără {songRules}
          </span>
        )}
      </td>
    </tr>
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
  res,
  summary,
  onRetry,
  retrying,
}: {
  res: Res<CatalogueSong[]>;
  summary: Summary | null;
  onRetry: () => void;
  retrying: boolean;
}) {
  const songs = res.data;
  const clear = songs ? songs.filter((s) => s.rights === "clear").length : 0;
  return (
    <section className="cn-section" aria-labelledby="cn-cat-h">
      <h2 id="cn-cat-h">Gata de licențiat?</h2>
      <p className="cn-sub">
        {songs && songs.length
          ? `${fmtInt(clear)} din ${fmtInt(songs.length)} ${plural(songs.length, "piesă are", "piese au", "de piese au")} drepturile clare. Doar acestea sunt oferite clienților. Stare exemplu, pentru demo.`
          : "Doar piesele cu drepturile clare sunt oferite clienților. Stare exemplu, pentru demo."}
      </p>
      {!songs && !res.failed && <Notice><p>Încărcăm catalogul.</p></Notice>}
      {!songs && res.failed && (
        <Notice>
          <p>Catalogul nu a putut fi citit de la server.</p>
          <Retry onRetry={onRetry} retrying={retrying} />
        </Notice>
      )}
      {songs && songs.length === 0 && (
        <Notice><p>Catalogul e gol. Piesele apar aici după ce sunt adăugate în catalog.</p></Notice>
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
                    <span className="cn-id cn-num">{s.song_id}</span>
                  </td>
                  <td data-label="Drepturi"><RightsDot rights={s.rights} /></td>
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

export function RulesSection({
  res,
  summary,
  onRetry,
  retrying,
}: {
  res: Res<CatalogueSong[]>;
  summary: Summary | null;
  onRetry: () => void;
  retrying: boolean;
}) {
  const songs = res.data;
  return (
    <section className="cn-section" aria-labelledby="cn-rules-h">
      <h2 id="cn-rules-h">Regulile artiștilor</h2>
      <p className="cn-sub">Ce categorii refuză fiecare artist și ce parte din fiecare preț exemplu îi revine. Reguli exemplu pentru demo, nu pozițiile reale ale artiștilor.</p>
      {!songs && !res.failed && <Notice><p>Încărcăm regulile artiștilor.</p></Notice>}
      {!songs && res.failed && (
        <Notice>
          <p>Regulile nu au putut fi citite de la server.</p>
          <Retry onRetry={onRetry} retrying={retrying} />
        </Notice>
      )}
      {songs && songs.length === 0 && (
        <Notice><p>Nicio regulă încă. Regulile apar aici odată cu piesele din catalog.</p></Notice>
      )}
      {songs && songs.length > 0 && (
        <ul className="cn-rules">
          {songs.map((s) => {
            const bySong = summary?.bySong ?? null;
            const refusedToday = bySong ? bySong[s.song_id]?.refused ?? (bySong[s.song_id] ? null : 0) : null;
            const share = s.artist_share;
            return (
              <li key={s.song_id} className="cn-rule">
                <div className="cn-rule__song">
                  <span className="cn-strong">{s.title ?? s.song_id}</span>
                  {refusedToday !== null && (
                    <span className="cn-small">
                      {fmtInt(refusedToday)} {plural(refusedToday, "cerere refuzată", "cereri refuzate", "de cereri refuzate")} azi
                    </span>
                  )}
                </div>
                <div className="cn-rule__cats">
                  <span className="cn-label">Categorii refuzate</span>
                  {s.refused_categories === null ? (
                    <span>{DASH}</span>
                  ) : s.refused_categories.length === 0 ? (
                    <span className="cn-muted">niciuna, acceptă orice categorie</span>
                  ) : (
                    <ul className="cn-chips">
                      {s.refused_categories.map((c) => (
                        <li key={c} className="cn-chip">{categoryLabel(c)}</li>
                      ))}
                    </ul>
                  )}
                </div>
                <div className="cn-rule__share">
                  <span className="cn-label">Partea artistului</span>
                  <span className="cn-num">{share !== null ? fmtPct(share) : DASH}</span>
                  <span className="cn-meter" aria-hidden="true">
                    {share !== null && share > 0 && (
                      <span className="cn-meter__fill" style={{ width: `${Math.min(1, share) * 100}%` }} />
                    )}
                  </span>
                  <span className="cn-small">din fiecare preț exemplu</span>
                </div>
              </li>
            );
          })}
        </ul>
      )}
    </section>
  );
}

// ---------- the page ----------

function readMockFlag(): boolean {
  // Same switches as the shell's mock mode: ?mock=1, VITE_MOCK=1 or `vite --mode mock`.
  if (import.meta.env.VITE_MOCK === "1" || import.meta.env.MODE === "mock") return true;
  try {
    return new URLSearchParams(window.location.search).get("mock") === "1";
  } catch {
    return false;
  }
}

export default function Console() {
  const mock = useMemo(readMockFlag, []);
  const source = useMemo<Source>(() => (mock ? createMockSource() : apiSource), [mock]);
  const { sales, summary, catalogue, lastOk, retry, retrying } = useConsoleData(source);
  const { fresh, announce } = useNewRows(sales.data);

  const merged = useMemo(
    () => mergeSummary(summary.data, sales.data ? deriveSummary(sales.data) : null),
    [summary.data, sales.data],
  );
  const titles = useMemo(() => {
    const m = new Map<string, string>();
    catalogue.data?.forEach((s) => s.title && m.set(s.song_id, s.title));
    return m;
  }, [catalogue.data]);
  const rules = useMemo(() => new Map((catalogue.data ?? []).map((s) => [s.song_id, s] as const)), [catalogue.data]);

  const nothingYet = !sales.data && !summary.data && !catalogue.data;
  const allFailed = sales.failed && summary.failed && catalogue.failed;

  return (
    <main className="cn">
      <header className="cn-head">
        <div>
          <nav className="ac-tabs" aria-label="Consola">
            <Link className="ac-tab" to={mock ? "/console/artist?mock=1" : "/console/artist"}>
              Consola artistului
            </Link>
            <span className="ac-tab is-on" aria-current="page">
              Licențe, live
            </span>
          </nav>
          <h1>Consola casei de discuri</h1>
          <p className="cn-sub">Ce s-a licențiat azi, cum se împarte fiecare preț exemplu și ce au refuzat regulile artiștilor.</p>
        </div>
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
      </header>

      <p className="cn-sr" aria-live="polite">{announce}</p>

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

          <section aria-label="Cifrele de azi">
            <Figures summary={merged} loading={!merged && !summary.failed && !sales.failed} />
          </section>

          <SalesSection res={sales} titles={titles} rules={rules} fresh={fresh} onRetry={retry} retrying={retrying} />

          <div className="cn-two">
            <CatalogueSection res={catalogue} summary={merged} onRetry={retry} retrying={retrying} />
            <RulesSection res={catalogue} summary={merged} onRetry={retry} retrying={retrying} />
          </div>
        </>
      )}
    </main>
  );
}
