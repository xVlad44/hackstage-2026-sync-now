// The artist's console (picked on 12 Dec from the /design-shotgun board: V4, "V2 + V3"). On top, the requests that
// wait for the artist, one at a time, with the client's clip, the example price and Aprobă / Refuză. Below, the
// songs: "Toate piesele" first (the rules for the whole catalogue), then each song with the artist's price, the
// three lanes (Automat, Doar cu acord, Niciodată) and its brands. Polls the waiting requests every two seconds
// (CONTRACTS decision 6). ?mock=1 swaps in example data.

import { useCallback, useEffect, useMemo, useState } from "react";
import type { ReactNode } from "react";
import { Link } from "react-router-dom";
import { mediaUrl } from "../api";
import "./console.css";
import "./artist.css";
import {
  MODES,
  MODE_LABEL,
  artistApiSource,
  countModes,
  createArtistMockSource,
  modeForAll,
  parsePrice,
  waitingFor,
  ArtistApiError,
} from "./artistData";
import type { ArtistSource, BrandRule, Category, Mode, PendingSale, Rules, RulesSong } from "./artistData";
import type { Summary } from "./data";
import { fmtInt, fmtMoney, kindLabel, monthsLabel, platformLabel, territoryLabel, videosLabel } from "./words";

const POLL_MS = 2000;

function readMockFlag(): boolean {
  if (import.meta.env.VITE_MOCK === "1" || import.meta.env.MODE === "mock") return true;
  try {
    return new URLSearchParams(window.location.search).get("mock") === "1";
  } catch {
    return false;
  }
}

const errText = (e: unknown) => (e instanceof ArtistApiError || e instanceof Error ? e.message : "Eroare necunoscută.");

function describeUse(sale: PendingSale): string {
  const u = sale.use;
  if (!u) return "";
  return [
    u.platforms.map(platformLabel).join(", "),
    u.paid === null ? null : u.paid ? "promovat plătit" : "organic",
    territoryLabel(u.territory),
    videosLabel(u.videos),
    monthsLabel(u.months),
  ]
    .filter(Boolean)
    .join(" · ");
}

/* ---------------------------------------------------------------- data */

function useArtist(source: ArtistSource) {
  const [rules, setRules] = useState<Rules | null>(null);
  const [rulesError, setRulesError] = useState<string | null>(null);
  const [pending, setPending] = useState<PendingSale[] | null>(null);
  const [summary, setSummary] = useState<Summary | null>(null);
  const [offline, setOffline] = useState(false);
  const [toast, setToast] = useState("");
  const [busy, setBusy] = useState<string | null>(null);

  // a message stays four seconds, then the line is empty again
  useEffect(() => {
    if (!toast) return;
    const t = window.setTimeout(() => setToast(""), 4000);
    return () => window.clearTimeout(t);
  }, [toast]);

  const loadRules = useCallback(async () => {
    try {
      setRules(await source.rules());
      setRulesError(null);
    } catch (e) {
      setRulesError(errText(e));
    }
  }, [source]);

  useEffect(() => {
    void loadRules();
  }, [loadRules]);

  useEffect(() => {
    let alive = true;
    let timer: number | undefined;
    const loop = async () => {
      const [a, b] = await Promise.allSettled([source.pending(), source.summary()]);
      if (!alive) return;
      if (a.status === "fulfilled") setPending(a.value);
      if (b.status === "fulfilled") setSummary(b.value);
      setOffline(a.status === "rejected");
      timer = window.setTimeout(loop, POLL_MS);
    };
    void loop();
    return () => {
      alive = false;
      window.clearTimeout(timer);
    };
  }, [source]);

  /** Every change goes to the server, then the rules are read again: the screen shows what the server keeps. */
  const run = useCallback(
    async (key: string, done: string, work: () => Promise<unknown>) => {
      setBusy(key);
      try {
        await work();
        setToast(done);
      } catch (e) {
        setToast(`Nu s-a salvat: ${errText(e)}`);
      } finally {
        await loadRules();
        setBusy(null);
      }
    },
    [loadRules],
  );

  const label = useCallback((cat: string | null) => rules?.categories.find((c) => c.id === cat)?.label ?? cat ?? "", [rules]);
  const title = useCallback((id: string | null) => rules?.songs.find((s) => s.song_id === id)?.title ?? id ?? "", [rules]);

  return {
    rules,
    rulesError,
    pending,
    summary,
    offline,
    toast,
    busy,
    label,
    title,
    reload: loadRules,
    setMode: (song: RulesSong, cat: string, mode: Mode) =>
      run(`${song.song_id}:${cat}`, `${song.title}, ${label(cat)}: ${MODE_LABEL[mode]}`, () => source.setSong(song.song_id, { categories: { [cat]: mode } })),
    setAll: (cat: string, mode: Mode) => run(`all:${cat}`, `Toate piesele, ${label(cat)}: ${MODE_LABEL[mode]}`, () => source.setAll({ [cat]: mode })),
    copyToAll: (song: RulesSong) =>
      run(`copy:${song.song_id}`, `Regulile piesei ${song.title} se aplică acum la toate piesele`, () => source.setAll({ ...song.categories })),
    setPrice: (song: RulesSong, base: number | null) =>
      run(`price:${song.song_id}`, base === null ? `${song.title}: prețul vine din grilă` : `${song.title}: ${base} EUR, preț exemplu`, () =>
        source.setSong(song.song_id, { price_base: base }),
      ),
    setBrand: (brand: string, status: "approved" | "blocked" | "none", scope: string) =>
      run(
        `brand:${brand}`,
        status === "none" ? `${brand} scos din listă` : `${brand}: ${status === "approved" ? "validat" : "blocat"}`,
        () => source.setBrand(brand, status, scope),
      ),
    decide: async (sale: PendingSale, decision: "approve" | "refuse", remember: boolean) => {
      setBusy(sale.sale_id);
      try {
        const r = await source.decide(sale.sale_id, decision, remember);
        setPending((all) => (all ?? []).filter((p) => p.sale_id !== sale.sale_id));
        setToast(
          r.status === "draft_issued"
            ? `Draft emis pentru ${sale.customer_name ?? "client"}${r.licence_id ? `: ${r.licence_id}` : ""}`
            : `Refuzat: ${sale.customer_name ?? "client"}, ${label(sale.category)}`,
        );
        if (remember) await loadRules();
      } catch (e) {
        setToast(e instanceof ArtistApiError && e.status === 409 ? "Cererea a fost deja decisă." : `Nu s-a trimis decizia: ${errText(e)}`);
        setPending((all) => (all ?? []).filter((p) => !(e instanceof ArtistApiError && e.status === 409 && p.sale_id === sale.sale_id)));
      } finally {
        setBusy(null);
      }
    },
  };
}
type Artist = ReturnType<typeof useArtist>;

/* ---------------------------------------------------------------- small pieces */

function Dot({ mode }: { mode: Mode | "mixed" }) {
  return <span className={`ac-dot ac-dot--${mode}`} aria-hidden="true" />;
}

function Meter({ c }: { c: Record<Mode, number> }) {
  return (
    <span className="ac-meter" role="img" aria-label={`${c.auto} automat, ${c.approval} cu acord, ${c.refused} niciodată`}>
      <span className="ac-meter-auto" style={{ flexGrow: c.auto }} />
      <span className="ac-meter-approval" style={{ flexGrow: c.approval }} />
      <span className="ac-meter-refused" style={{ flexGrow: c.refused }} />
    </span>
  );
}

function PriceField({ a, song }: { a: Artist; song: RulesSong }) {
  const own = song.price.source === "artist";
  const [text, setText] = useState(own && song.price.base !== null ? String(song.price.base) : "");
  const [bad, setBad] = useState(false);
  useEffect(() => {
    setText(own && song.price.base !== null ? String(song.price.base) : "");
    setBad(false);
  }, [own, song.price.base, song.song_id]);

  const commit = () => {
    const v = parsePrice(text);
    if (v === undefined) {
      setBad(true);
      return;
    }
    const current = own ? song.price.base : null;
    if (v !== current) void a.setPrice(song, v);
  };

  return (
    <div className="ac-price">
      <label className="ac-price-input">
        <span className="visually-hidden">Preț stabilit de artist pentru {song.title}, în EUR</span>
        <input
          className="input"
          inputMode="numeric"
          value={text}
          aria-invalid={bad}
          placeholder={song.price.base !== null ? String(song.price.base) : ""}
          onChange={(e) => {
            setText(e.target.value);
            setBad(false);
          }}
          onBlur={commit}
          onKeyDown={(e) => {
            if (e.key === "Enter") commit();
          }}
        />
        <span className="ac-price-unit">EUR exemplu</span>
      </label>
      <span className={bad ? "ac-price-src ac-price-src--bad" : "ac-price-src"}>
        {bad ? (
          "Scrie un număr întreg de euro."
        ) : own ? (
          <button type="button" className="ac-link" onClick={() => void a.setPrice(song, null)}>
            Înapoi la grilă
          </button>
        ) : (
          "din grilă"
        )}
      </span>
    </div>
  );
}

function Brands({ a, songs, brands, scope }: { a: Artist; songs: RulesSong[]; brands: BrandRule[]; scope?: string }) {
  const [name, setName] = useState("");
  const shown = scope ? brands.filter((b) => b.scope === "all" || b.scope === scope) : brands;
  const where = scope ?? "all";
  const group = (status: BrandRule["status"], title: string, empty: string) => {
    const items = shown.filter((b) => b.status === status);
    return (
      <div>
        <h3 className="ac-h3">
          <Dot mode={status === "approved" ? "auto" : "refused"} /> {title}
        </h3>
        {items.length ? (
          <ul className="ac-brand-list">
            {items.map((b) => (
              <li key={`${b.brand}-${b.scope}`} className={`ac-brand ac-brand--${b.status}`}>
                <span className="ac-brand-name">{b.brand}</span>
                <span className="ac-brand-scope">{b.scope === "all" ? "toate piesele" : songs.find((s) => s.song_id === b.scope)?.title ?? b.scope}</span>
                <button type="button" className="ac-x" aria-label={`Scoate ${b.brand} din listă`} onClick={() => void a.setBrand(b.brand, "none", b.scope)}>
                  ×
                </button>
              </li>
            ))}
          </ul>
        ) : (
          <p className="ac-empty">{empty}</p>
        )}
      </div>
    );
  };
  const add = (status: "approved" | "blocked") => {
    const n = name.trim();
    if (!n) return;
    void a.setBrand(n, status, where);
    setName("");
  };
  return (
    <section className="ac-brands panel" aria-label="Branduri">
      <div className="ac-brands-cols">
        {group("approved", "Branduri validate", "Niciun brand validat.")}
        {group("blocked", "Branduri blocate", "Niciun brand blocat.")}
      </div>
      <form
        className="ac-brand-form"
        onSubmit={(e) => {
          e.preventDefault();
          add("approved");
        }}
      >
        <input className="input" value={name} placeholder="Numele brandului" aria-label="Numele brandului" maxLength={80} onChange={(e) => setName(e.target.value)} />
        <button type="submit" className="btn btn-secondary" disabled={!name.trim()}>
          Validează
        </button>
        <button type="button" className="btn btn-secondary" disabled={!name.trim()} onClick={() => add("blocked")}>
          Blochează
        </button>
      </form>
      <p className="ac-muted">{scope ? "Pentru această piesă." : "Pentru toate piesele."} Un brand validat trece automat; unul blocat e refuzat mereu.</p>
    </section>
  );
}

/** The three lanes; for the whole catalogue a fourth one holds the industries that differ from song to song. */
function Lanes({ label, cats, modeOf, onMove }: { label: string; cats: Category[]; modeOf: (cat: string) => Mode | "mixed"; onMove: (cat: string, m: Mode) => void }) {
  const [open, setOpen] = useState<string | null>(null);
  const groups: { id: Mode | "mixed"; label: string; cats: Category[] }[] = MODES.map((m) => ({ id: m.id, label: m.label, cats: cats.filter((c) => modeOf(c.id) === m.id) }));
  const mixed = cats.filter((c) => modeOf(c.id) === "mixed");
  if (mixed.length) groups.push({ id: "mixed", label: "Diferă pe piese", cats: mixed });
  return (
    <div className={mixed.length ? "ac-lanes ac-lanes--4" : "ac-lanes"} aria-label={`Industriile pentru ${label}`}>
      {groups.map((lane) => (
        <div key={lane.id} className={`ac-lane ac-lane--${lane.id}`}>
          <h3 className="ac-h3">
            <Dot mode={lane.id} /> {lane.label} <span className="ac-count">{lane.cats.length}</span>
          </h3>
          <ul className="ac-lane-list">
            {lane.cats.map((c) => (
              <li key={c.id}>
                {open === c.id ? (
                  <div className="ac-move" role="group" aria-label={`Mută ${c.label}`}>
                    {MODES.filter((m) => m.id !== lane.id).map((m) => (
                      <button
                        key={m.id}
                        type="button"
                        className={`ac-move-btn ac-move-btn--${m.id}`}
                        onClick={() => {
                          onMove(c.id, m.id);
                          setOpen(null);
                        }}
                      >
                        → {m.label}
                      </button>
                    ))}
                    <button type="button" className="ac-x" aria-label="Închide" onClick={() => setOpen(null)}>
                      ×
                    </button>
                  </div>
                ) : (
                  <button type="button" className="chip ac-lane-chip" aria-label={`${c.label}: ${lane.label}. Mută`} onClick={() => setOpen(c.id)}>
                    {c.label}
                  </button>
                )}
              </li>
            ))}
            {lane.cats.length === 0 && <li className="ac-empty">Nicio industrie.</li>}
          </ul>
        </div>
      ))}
    </div>
  );
}

function RequestCard({ a, sale }: { a: Artist; sale: PendingSale }) {
  const [remember, setRemember] = useState(false);
  const use = describeUse(sale);
  const waiting = waitingFor(sale.created_at);
  const busy = a.busy === sale.sale_id;
  return (
    <article className="ac-req panel" aria-label={`Cerere de la ${sale.customer_name ?? "client"}`}>
      <div className="ac-req-clip">
        {sale.video_path ? (
          <video src={mediaUrl(sale.video_path)} muted loop playsInline autoPlay preload="metadata" aria-label="Clipul clientului" />
        ) : (
          <span className="ac-req-play" aria-hidden="true">
            ▶
          </span>
        )}
        <span className="ac-req-clip-label">{sale.video_path ? "Clipul clientului" : "Fără clip încă"}</span>
      </div>
      <div className="ac-req-body">
        <p className="ac-req-top">
          <span className="ac-pill">
            <Dot mode="approval" />
            {a.label(sale.category)}
          </span>
          {waiting && <span className="ac-muted">{waiting}</span>}
        </p>
        <h3 className="ac-req-who">{sale.customer_name ?? "Client"}</h3>
        <p className="ac-muted">
          {kindLabel(sale.customer_kind)} · vrea piesa <strong>{a.title(sale.song_id)}</strong>
        </p>
        {use && <p className="ac-req-use">{use}</p>}
        {sale.price && (
          <p className="ac-req-price">
            {fmtMoney(sale.price.amount, sale.price.currency)} <span className="ac-tag">exemplu</span>
          </p>
        )}
        <label className="ac-check">
          <input type="checkbox" checked={remember} onChange={(e) => setRemember(e.target.checked)} />
          <span>Ține minte decizia pentru acest brand</span>
        </label>
        <div className="ac-req-actions">
          <button type="button" className="btn btn-primary" disabled={busy} onClick={() => void a.decide(sale, "approve", remember)}>
            Aprobă
          </button>
          <button type="button" className="btn btn-secondary" disabled={busy} onClick={() => void a.decide(sale, "refuse", remember)}>
            Refuză
          </button>
        </div>
      </div>
    </article>
  );
}

function Stats({ a }: { a: Artist }) {
  const items: [string, ReactNode][] = [
    ["Așteaptă", a.pending ? fmtInt(a.pending.length) : "—"],
    ["Drafturi emise azi", fmtInt(a.summary?.issuedToday)],
    ["Refuzate de reguli", fmtInt(a.summary?.refused)],
  ];
  return (
    <dl className="ac-stats">
      {items.map(([k, v]) => (
        <div key={k}>
          <dt>{k}</dt>
          <dd>{v}</dd>
        </div>
      ))}
    </dl>
  );
}

/* ---------------------------------------------------------------- sections */

function Waiting({ a }: { a: Artist }) {
  const queue = a.pending;
  const first = queue?.[0];
  return (
    <section className="ac-now" aria-label="Cererile care așteaptă">
      <div className="ac-now-head">
        <h2 className="ac-h2">{queue === null ? "Citim cererile" : first ? "Așteaptă acordul tău" : "Nicio cerere nu așteaptă"}</h2>
        {queue && queue.length > 1 && (
          <p className="ac-muted">Urmează: {queue.slice(1).map((q) => `${q.customer_name ?? "client"} (${a.label(q.category)})`).join(", ")}</p>
        )}
      </div>
      {first ? (
        <div className="ac-stack">
          <RequestCard key={first.sale_id} a={a} sale={first} />
          {queue.slice(1, 3).map((q, i) => (
            <div key={q.sale_id} className={`ac-peek ac-peek--${i + 1}`} aria-hidden="true" />
          ))}
        </div>
      ) : queue ? (
        <p className="ac-done panel">
          <span className="ac-done-mark" aria-hidden="true">
            ✓
          </span>
          Regulile tale decid singure restul cererilor.
        </p>
      ) : null}
    </section>
  );
}

function Songs({ a, rules }: { a: Artist; rules: Rules }) {
  const [id, setId] = useState<string>("all");
  const song = rules.songs.find((s) => s.song_id === id) ?? null;
  const cats = rules.categories;
  const total = useMemo(() => {
    const t: Record<Mode, number> = { auto: 0, approval: 0, refused: 0 };
    for (const s of rules.songs) {
      const c = countModes(s, cats);
      t.auto += c.auto;
      t.approval += c.approval;
      t.refused += c.refused;
    }
    return t;
  }, [rules.songs, cats]);

  return (
    <section className="ac-songs" aria-label="Piesele tale">
      <h2 className="ac-h2">Piesele tale</h2>
      <div className="ac-grid">
        <nav className="ac-songlist" aria-label="Piese">
          <button
            type="button"
            className={id === "all" ? "ac-songcard ac-songcard--all option is-on" : "ac-songcard ac-songcard--all option"}
            aria-current={id === "all" ? "true" : undefined}
            onClick={() => setId("all")}
          >
            <span className="ac-songcard-top">
              <span className="ac-song">Toate piesele</span>
              <span className="ac-songcard-price">{rules.songs.length} piese</span>
            </span>
            <Meter c={total} />
            <span className="ac-muted">Regulile de bază pentru tot catalogul</span>
          </button>
          {rules.songs.map((s) => {
            const c = countModes(s, cats);
            return (
              <button
                key={s.song_id}
                type="button"
                className={s.song_id === id ? "ac-songcard option is-on" : "ac-songcard option"}
                aria-current={s.song_id === id ? "true" : undefined}
                onClick={() => setId(s.song_id)}
              >
                <span className="ac-songcard-top">
                  <span className="ac-song">{s.title}</span>
                  {s.price.base !== null && <span className="ac-songcard-price">{fmtMoney(s.price.base, s.price.currency)}</span>}
                </span>
                <Meter c={c} />
                <span className="ac-muted">
                  {c.approval} cu acord · {c.refused} niciodată
                </span>
              </button>
            );
          })}
        </nav>

        <section className="ac-detail pane" aria-label={song ? `Regulile piesei ${song.title}` : "Regulile pentru toate piesele"}>
          <div className="ac-detail-head">
            <div>
              <h2 className="ac-h2 ac-h2--big">{song ? song.title : "Toate piesele"}</h2>
              <p className="ac-muted">
                {song
                  ? [song.artist, song.rights === "to_check" ? "drepturi de verificat" : song.rights === "excluded" ? "exclusă din ofertă" : "drepturi verificate"]
                      .filter(Boolean)
                      .join(" · ")
                  : "O industrie mutată aici se schimbă la toate piesele."}
              </p>
            </div>
            {song && (
              <div className="ac-detail-price">
                <p className="label">Preț stabilit de artist</p>
                <PriceField a={a} song={song} />
              </div>
            )}
          </div>

          {song ? (
            <Lanes label={song.title} cats={cats} modeOf={(c) => song.categories[c] ?? "auto"} onMove={(c, m) => void a.setMode(song, c, m)} />
          ) : (
            <Lanes label="toate piesele" cats={cats} modeOf={(c) => modeForAll(rules.songs, c)} onMove={(c, m) => void a.setAll(c, m)} />
          )}

          {song && (
            <div className="ac-detail-foot">
              <button type="button" className="btn btn-secondary" onClick={() => void a.copyToAll(song)}>
                Aplică aceste reguli la toate piesele
              </button>
            </div>
          )}

          <Brands a={a} songs={rules.songs} brands={rules.brands} scope={song?.song_id} />
        </section>
      </div>
    </section>
  );
}

/* ---------------------------------------------------------------- the page */

export default function ArtistConsole() {
  const mock = useMemo(readMockFlag, []);
  const source = useMemo<ArtistSource>(() => (mock ? createArtistMockSource() : artistApiSource), [mock]);
  const a = useArtist(source);

  return (
    <main className="ac">
      <header className="ac-head">
        <div>
          <nav className="ac-tabs" aria-label="Consola">
            <span className="ac-tab is-on" aria-current="page">
              Consola artistului
            </span>
            <Link className="ac-tab" to={mock ? "/console?mock=1" : "/console"}>
              Licențe, live
            </Link>
          </nav>
          <h1 className="ac-h1">Consola artistului</h1>
          <p className="ac-muted ac-live">
            <span className={a.offline ? "ac-live-dot ac-live-dot--off" : "ac-live-dot"} aria-hidden="true" />
            {mock ? "Date de exemplu, nu de la server" : a.offline ? "Fără legătură cu serverul. Încercăm din nou." : "Live, cererile se verifică la fiecare 2 secunde"}
          </p>
        </div>
        <Stats a={a} />
      </header>

      <Waiting a={a} />

      {a.rules ? (
        <Songs a={a} rules={a.rules} />
      ) : a.rulesError ? (
        <section className="ac-down panel" role="alert">
          <h2 className="ac-h2">Nu am putut citi regulile</h2>
          <p className="ac-muted">{a.rulesError}</p>
          <button type="button" className="btn btn-secondary" onClick={() => void a.reload()}>
            Încearcă din nou
          </button>
        </section>
      ) : (
        <p className="ac-muted" role="status">
          Citim regulile pieselor
        </p>
      )}

      <p className="ac-toast" role="status" aria-live="polite">
        {a.toast}
      </p>
    </main>
  );
}
