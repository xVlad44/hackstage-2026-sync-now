// The artist's console: one artist's page (?artist=<name>; with none, the artist with the most songs). A picker
// changes the artist: a filtered view, not a sign-in. On top, today's figures (GET /api/insights/today?artist=) and
// the requests that wait for this artist, one at a time, with the customer's montage (sound and pause), the example
// price and Aprobă / Refuză (sent with by: "artist"). Below, the artist's songs: a paged column ("Toate piesele
// mele" pinned on top, a search, 8 songs a page; the chosen song stays in the address as &song=<id>) and the chosen
// song's rules as a kanban board (Automat, Doar cu acord, Niciodată; cards move by drag or by "Mută la"), its
// price and its brands. A change for all the artist's songs asks first, naming how many change; every rule change
// can be undone for 10 seconds. The requests are read every 2 s, the rules every 5 s (not while a card is being
// dragged, a menu or a question is open, or a price is being typed). ?mock=1 swaps in example data;
// ?mock=1&mockfail=1 also makes every rule move fail, to judge how a card goes back.

import { useCallback, useEffect, useId, useMemo, useRef, useState } from "react";
import type { FocusEvent, ReactNode } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { mediaUrl } from "../api";
import "./console.css";
import "./sections/rules.css";
import "./artist.css";
import {
  MODE_LABEL,
  PRICE_MAX,
  PRICE_MIN,
  artistApiSource,
  artistsIn,
  brandsOf,
  canRemember,
  countModes,
  createArtistMockSource,
  isMissingRoute,
  modeForAll,
  modeOf,
  parsePrice,
  songsOf,
  splitFor,
  splitText,
  topArtist,
  usualModes,
  waitingFor,
  ArtistApiError,
} from "./artistData";
import type { AdLook, ArtistSource, BrandRule, Category, CategoryGroup, Mode, PendingSale, ProposedChange, Rules, RulesProposal, RulesSong, Today } from "./artistData";
import { creditsInclude } from "./data";
import { byLabel, fmtInt, fmtMoney, kindLabel, lowerFirst, monthsLabel, platformLabel, plural, territoryLabel, videosLabel } from "./words";
import { ClipPlayer } from "./requests/Clip";
import { Busy } from "./sections/rulesParts";
import { Board } from "./artist/Board";
import type { MoveQuestion } from "./artist/Board";
import { Mark } from "./artist/parts";
import { SongList, rightsNote, useSongPaging } from "./artist/SongList";

const POLL_MS = 2000;
const RULES_MS = 5000;
const UNDO_S = 10;
/** How many songs an undo writes back at once. */
const UNDO_BATCH = 6;

function readParam(name: string): string | null {
  try {
    return new URLSearchParams(window.location.search).get(name);
  } catch {
    return null;
  }
}

function readMockFlag(): boolean {
  if (import.meta.env.VITE_MOCK === "1" || import.meta.env.MODE === "mock") return true;
  return readParam("mock") === "1";
}

/** ?mockfail=1 on the example data: every rule move is refused, so the way a card goes back can be judged. */
function failingMoves(source: ArtistSource): ArtistSource {
  const refuse = () => Promise.reject(new ArtistApiError(503, "Serverul nu a salvat (eroare de exemplu)."));
  return { ...source, setSong: (id, change) => (change.categories ? refuse() : source.setSong(id, change)), setAll: refuse };
}

const errText = (e: unknown) => (e instanceof ArtistApiError || e instanceof Error ? e.message : "Eroare necunoscută.");
const songsWord = (n: number) => `${fmtInt(n)} ${plural(n, "piesă", "piese", "de piese")}`;

/** "15:22" */
function hourOf(iso: string | null): string | null {
  if (!iso) return null;
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? null : d.toLocaleTimeString("ro-RO", { hour: "2-digit", minute: "2-digit" });
}

const MONTHS = ["ian.", "feb.", "mar.", "apr.", "mai", "iun.", "iul.", "aug.", "sept.", "oct.", "nov.", "dec."];

/** "azi, 15:22" or "11 dec., 15:22" */
function whenOf(iso: string | null): string {
  const hm = hourOf(iso);
  if (!iso || !hm) return "—";
  const d = new Date(iso);
  if (d.toDateString() === new Date().toDateString()) return `azi, ${hm}`;
  return `${d.getDate()} ${MONTHS[d.getMonth()] ?? ""}, ${hm}`;
}

function describeUse(sale: PendingSale): string {
  const u = sale.use;
  if (!u) return "";
  return [
    u.platforms.map(platformLabel).join(", "),
    u.paid === null ? null : u.paid ? "promovare plătită" : "organic",
    territoryLabel(u.territory),
    videosLabel(u.videos),
    monthsLabel(u.months),
  ]
    .filter(Boolean)
    .join(" · ");
}

function rightsWords(rights: string | null): string {
  return rightsNote(rights) ?? "drepturi verificate";
}

/* ---------------------------------------------------------------- the address */

/** ?artist=<name>&song=<id>, keeping every other parameter (mock=1). */
function useAddress() {
  const [params, setParams] = useSearchParams();
  const artist = params.get("artist")?.trim() || null;
  const song = params.get("song")?.trim() || null;
  const set = useCallback(
    (change: { artist?: string | null; song?: string | null }, replace: boolean) => {
      setParams(
        (prev) => {
          const next = new URLSearchParams(prev);
          for (const [k, v] of Object.entries(change)) {
            if (v) next.set(k, v);
            else next.delete(k);
          }
          return next;
        },
        { replace },
      );
    },
    [setParams],
  );
  return { artist, song, set };
}

/* ---------------------------------------------------------------- data */

interface Restore {
  song_id: string;
  categories: Record<string, Mode>;
}

interface Undo {
  id: number;
  text: string;
  restore: Restore[];
  left: number;
  running: boolean;
}

type Result<T> = { ok: true; value: T } | { ok: false; message: string };

/** The model's look at one request's ad, kept for the session. */
type Look = { state: "busy" } | { state: "done"; look: AdLook } | { state: "failed"; message: string };

/** What the model's answer for the rules panel turned into. */
type Proposed = { ok: true; proposal: RulesProposal } | { ok: false; message: string } | { ok: false; missing: true };

/** "Claude" for the model; the example's stand-in says it is one. */
const byModel = (writtenBy: string | null) => writtenBy !== "example";

function useArtist(source: ArtistSource, artist: string | null, example: boolean) {
  // the rules as read for one artist (the engine may keep only that artist's songs and brands)
  const [read, setRead] = useState<{ artist: string | null; rules: Rules } | null>(null);
  const rules = read && read.artist === artist ? read.rules : null;
  // every artist of the catalogue, from one read without a filter: the picker and the default artist
  const [catalogue, setCatalogue] = useState<{ artists: string[]; top: string | null } | null>(null);
  const [rulesError, setRulesError] = useState<string | null>(null);
  const [pending, setPending] = useState<PendingSale[] | null>(null);
  const [today, setToday] = useState<Today | null>(null);
  const [offline, setOffline] = useState(false);
  const [toast, setToast] = useState("");
  const [announce, setAnnounce] = useState("");
  const [busy, setBusy] = useState<ReadonlySet<string>>(() => new Set());
  const [ruleNowRefused, setRuleNowRefused] = useState<ReadonlySet<string>>(() => new Set());
  const [undo, setUndo] = useState<Undo | null>(null);
  const [undoPaused, setUndoPaused] = useState(false);
  // the model's help: null until /api/health says, false on an older server (or after a 404)
  const [assist, setAssist] = useState<boolean | null>(null);
  // the category groups (GET /api/options); null on an older server: the board stays flat
  const [groups, setGroups] = useState<CategoryGroup[] | null>(null);
  const [looks, setLooks] = useState<Record<string, Look>>({});

  const rulesRef = useRef<Rules | null>(null);
  rulesRef.current = rules;
  const rulesJson = useRef("");
  const artistRef = useRef(artist);
  artistRef.current = artist;
  const holds = useRef(new Set<string>());
  const writeGen = useRef(0);
  const inflight = useRef(0);
  const fetchSeq = useRef(0);
  const applied = useRef(0);
  const undoSeq = useRef(0);
  const undoRef = useRef<Undo | null>(null);
  undoRef.current = undo;

  const say = useCallback((text: string, visible = true) => {
    if (visible) setToast(text);
    setAnnounce(text);
  }, []);

  // a message stays four seconds, then the line is empty again
  useEffect(() => {
    if (!toast) return;
    const t = window.setTimeout(() => setToast(""), 4000);
    return () => window.clearTimeout(t);
  }, [toast]);

  const hold = useCallback((key: string, on: boolean) => {
    if (on) holds.current.add(key);
    else holds.current.delete(key);
  }, []);

  /** Reads the rules. A regular read (`poll`) is dropped when a write started meanwhile or something on the page
   *  is held open; a read after a write always lands, unless a newer read already did. */
  const loadRules = useCallback(
    async (poll = false) => {
      const who = artistRef.current;
      if (!who) return;
      const seq = ++fetchSeq.current;
      const gen = writeGen.current;
      try {
        const next = await source.rules(who);
        if (seq < applied.current || who !== artistRef.current) return;
        if (poll && (gen !== writeGen.current || inflight.current > 0 || holds.current.size > 0)) return;
        applied.current = seq;
        const json = `${who}\u0000${JSON.stringify(next)}`;
        if (json !== rulesJson.current) {
          rulesJson.current = json;
          setRead({ artist: who, rules: next });
        }
        setRulesError(null);
      } catch (e) {
        if (!poll || !rulesRef.current) setRulesError(errText(e));
      }
    },
    [source],
  );

  // the catalogue's artists once (again every five seconds until it works), this artist's rules on arrival and
  // every five seconds after (the label's console may have changed something)
  useEffect(() => {
    let alive = true;
    let timer: number | undefined;
    let haveCatalogue = false;
    const readCatalogue = async () => {
      try {
        const all = await source.rules(null);
        if (!alive) return;
        haveCatalogue = true;
        setCatalogue({ artists: artistsIn(all.songs), top: topArtist(all.songs) });
      } catch (e) {
        if (alive && !artistRef.current) setRulesError(errText(e));
      }
    };
    const tick = async () => {
      if (!haveCatalogue) await readCatalogue();
      if (holds.current.size === 0 && inflight.current === 0) await loadRules(true);
      if (alive) timer = window.setTimeout(tick, RULES_MS);
    };
    void readCatalogue().then(() => {
      if (alive) timer = window.setTimeout(tick, RULES_MS);
    });
    return () => {
      alive = false;
      window.clearTimeout(timer);
    };
  }, [loadRules, source]);

  useEffect(() => {
    let alive = true;
    void source.assistReady().then((ready) => {
      if (alive) setAssist((now) => (now === false ? false : ready));
    });
    void source.groups().then((g) => {
      if (alive) setGroups(g);
    });
    return () => {
      alive = false;
    };
  }, [source]);

  // another artist: read their rules at once
  useEffect(() => {
    rulesJson.current = "";
    setRulesError(null);
    void loadRules();
  }, [artist, loadRules]);

  // the waiting requests and today's figures, every two seconds
  useEffect(() => {
    let alive = true;
    let timer: number | undefined;
    setToday(null);
    const loop = async () => {
      const [a, b] = await Promise.allSettled([source.pending(), artist ? source.today(artist) : Promise.resolve(null)]);
      if (!alive) return;
      if (a.status === "fulfilled") setPending(a.value);
      if (b.status === "fulfilled") setToday(b.value);
      setOffline(a.status === "rejected");
      timer = window.setTimeout(loop, POLL_MS);
    };
    void loop();
    return () => {
      alive = false;
      window.clearTimeout(timer);
    };
  }, [source, artist]);

  const mark = useCallback((key: string, on: boolean) => {
    setBusy((b) => {
      const n = new Set(b);
      if (on) n.add(key);
      else n.delete(key);
      return n;
    });
  }, []);

  /** Every change goes to the server, then the rules are read again: the screen shows what the server keeps. */
  const write = useCallback(
    async <T,>(key: string, work: () => Promise<T>): Promise<Result<T>> => {
      writeGen.current += 1;
      inflight.current += 1;
      mark(key, true);
      try {
        return { ok: true, value: await work() };
      } catch (e) {
        return { ok: false, message: errText(e) };
      } finally {
        inflight.current -= 1;
        await loadRules();
        mark(key, false);
      }
    },
    [loadRules, mark],
  );

  // the offer to undo counts down, and waits while the pointer or the focus is on it
  useEffect(() => {
    if (!undo || undoPaused || undo.running) return;
    const t = window.setTimeout(() => {
      setUndo((u) => (u && u.id === undo.id ? (u.left <= 1 ? null : { ...u, left: u.left - 1 }) : u));
    }, 1000);
    return () => window.clearTimeout(t);
  }, [undo, undoPaused]);

  const offerUndo = useCallback(
    (text: string, restore: Restore[]) => {
      say(text, restore.length === 0);
      setUndoPaused(false);
      setUndo(restore.length ? { id: ++undoSeq.current, text, restore, left: UNDO_S, running: false } : null);
    },
    [say],
  );

  const label = useCallback((cat: string | null) => rules?.categories.find((c) => c.id === cat)?.label ?? cat ?? "", [rules]);
  const title = useCallback((id: string | null) => rules?.songs.find((s) => s.song_id === id)?.title ?? id ?? "", [rules]);
  const fullModes = (song: RulesSong, cats: Category[]) => Object.fromEntries(cats.map((c) => [c.id, modeOf(song, c.id)])) as Record<string, Mode>;
  const now = (song: RulesSong) => rulesRef.current?.songs.find((s) => s.song_id === song.song_id) ?? song;

  return {
    rules,
    catalogue,
    rulesError,
    pending,
    today,
    offline,
    toast,
    announce,
    busy,
    ruleNowRefused,
    undo,
    assist,
    groups,
    looks,
    example,
    say,
    label,
    title,
    hold,
    reload: () => {
      setRulesError(null);
      return loadRules();
    },
    pauseUndo: setUndoPaused,

    /** One song, one category. Optimistic on the board; if the server refuses, the card goes back. */
    moveSong: async (song: RulesSong, cat: string, mode: Mode): Promise<boolean> => {
      const prev = modeOf(now(song), cat);
      const r = await write(`${song.song_id}:${cat}`, () => source.setSong(song.song_id, { categories: { [cat]: mode } }));
      if (!r.ok) {
        say(`Nu am putut muta ${label(cat)} la ${MODE_LABEL[mode]}: ${r.message}`);
        return false;
      }
      offerUndo(`${song.title}: ai mutat ${label(cat)} la ${MODE_LABEL[mode]}`, prev === mode ? [] : [{ song_id: song.song_id, categories: { [cat]: prev } }]);
      return true;
    },

    /** Several categories of one song in one save (a group card), with one undo. */
    moveSongMany: async (song: RulesSong, cats: string[], mode: Mode, what: string): Promise<boolean> => {
      const cur = now(song);
      const back: Record<string, Mode> = {};
      for (const c of cats) if (modeOf(cur, c) !== mode) back[c] = modeOf(cur, c);
      const target = Object.fromEntries(cats.map((c) => [c, mode])) as Record<string, Mode>;
      const r = await write(`${song.song_id}:many`, () => source.setSong(song.song_id, { categories: target }));
      if (!r.ok) {
        say(`Nu am putut muta ${what} la ${MODE_LABEL[mode]}: ${r.message}`);
        return false;
      }
      offerUndo(`${song.title}: ai mutat ${what} la ${MODE_LABEL[mode]}`, Object.keys(back).length ? [{ song_id: song.song_id, categories: back }] : []);
      return true;
    },

    /** Several categories for every song of the artist in one save (a group card on "Toate piesele mele"). */
    moveAllMany: async (cats: string[], mode: Mode, what: string): Promise<boolean> => {
      if (!artist) return false;
      const target = Object.fromEntries(cats.map((c) => [c, mode])) as Record<string, Mode>;
      const mine = songsOf(rulesRef.current?.songs ?? [], artist);
      const restore: Restore[] = [];
      for (const s of mine) {
        const back: Record<string, Mode> = {};
        for (const c of cats) if (modeOf(s, c) !== mode) back[c] = modeOf(s, c);
        if (Object.keys(back).length) restore.push({ song_id: s.song_id, categories: back });
      }
      const r = await write(`all:many:${cats.join(",")}`, () => source.setAll(target, artist));
      if (!r.ok) {
        say(`Nu am putut muta ${what} la ${MODE_LABEL[mode]}: ${r.message}`);
        return false;
      }
      offerUndo(`Ai mutat ${what} la ${MODE_LABEL[mode]}, la ${songsWord(r.value ?? mine.length)}`, restore);
      return true;
    },

    /** One category for every song of the artist (PUT /api/rules with "artist"). */
    moveAll: async (cat: string, mode: Mode): Promise<boolean> => {
      if (!artist) return false;
      const mine = songsOf(rulesRef.current?.songs ?? [], artist);
      const restore = mine.filter((s) => modeOf(s, cat) !== mode).map((s) => ({ song_id: s.song_id, categories: { [cat]: modeOf(s, cat) } }));
      const r = await write(`all:${cat}`, () => source.setAll({ [cat]: mode }, artist));
      if (!r.ok) {
        say(`Nu am putut muta ${label(cat)} la ${MODE_LABEL[mode]}: ${r.message}`);
        return false;
      }
      offerUndo(`Ai mutat ${label(cat)} la ${MODE_LABEL[mode]}, la ${songsWord(r.value ?? mine.length)}`, restore);
      return true;
    },

    /** The song's rules per category (not its price) for every song of the artist. */
    copyToAll: async (song: RulesSong, cats: Category[]): Promise<boolean> => {
      if (!artist) return false;
      const target = fullModes(now(song), cats);
      const restore: Restore[] = [];
      for (const s of songsOf(rulesRef.current?.songs ?? [], artist)) {
        const back: Record<string, Mode> = {};
        for (const c of cats) if (modeOf(s, c.id) !== target[c.id]) back[c.id] = modeOf(s, c.id);
        if (Object.keys(back).length) restore.push({ song_id: s.song_id, categories: back });
      }
      const r = await write(`copy:${song.song_id}`, () => source.setAll(target, artist));
      if (!r.ok) {
        say(`Nu am putut copia regulile: ${r.message}`);
        return false;
      }
      offerUndo(`Regulile piesei ${song.title} se aplică acum la toate piesele tale`, restore);
      return true;
    },

    undoLast: async () => {
      const u = undoRef.current;
      if (!u || u.running) return;
      setUndo({ ...u, running: true });
      const r = await write("undo", async () => {
        for (let i = 0; i < u.restore.length; i += UNDO_BATCH) {
          await Promise.all(u.restore.slice(i, i + UNDO_BATCH).map((x) => source.setSong(x.song_id, { categories: x.categories })));
        }
      });
      setUndo((cur) => (cur?.id === u.id ? null : cur));
      say(r.ok ? "Am pus la loc regulile de dinainte" : `Nu am putut anula tot: ${r.message}`);
    },

    /** The changes of a proposal, in one write for all the artist's songs, with the same undo as the board. */
    applyChanges: async (changes: ProposedChange[]): Promise<boolean> => {
      const cats = rulesRef.current?.categories ?? [];
      const target: Record<string, Mode> = {};
      for (const c of changes) if (cats.some((k) => k.id === c.category)) target[c.category] = c.to;
      if (!artist || Object.keys(target).length === 0) return false;
      const restore: Restore[] = [];
      for (const s of songsOf(rulesRef.current?.songs ?? [], artist)) {
        const back: Record<string, Mode> = {};
        for (const [cat, to] of Object.entries(target)) if (modeOf(s, cat) !== to) back[cat] = modeOf(s, cat);
        if (Object.keys(back).length) restore.push({ song_id: s.song_id, categories: back });
      }
      const r = await write("assist:apply", () => source.setAll(target, artist));
      if (!r.ok) {
        say(`Schimbările nu s-au salvat: ${r.message}`);
        return false;
      }
      const n = Object.keys(target).length;
      offerUndo(`Ai aplicat ${n} ${plural(n, "schimbare", "schimbări", "de schimbări")} la piesele tale`, restore);
      return true;
    },

    /** Asks the model for a proposal from the artist's words. Changes nothing. */
    proposeRules: async (text: string): Promise<Proposed> => {
      if (!artist) return { ok: false, message: "Alege întâi un artist." };
      try {
        return { ok: true, proposal: await source.proposeRules(artist, text, rulesRef.current?.categories ?? []) };
      } catch (e) {
        if (isMissingRoute(e)) {
          setAssist(false);
          return { ok: false, missing: true };
        }
        return { ok: false, message: errText(e) };
      }
    },

    /** What the model sees in a request's ad; asked only when the artist presses, kept for the session. */
    lookAtAd: async (sale: PendingSale) => {
      setLooks((m) => ({ ...m, [sale.sale_id]: { state: "busy" } }));
      try {
        const look = await source.lookAtAd(sale.sale_id);
        setLooks((m) => ({ ...m, [sale.sale_id]: { state: "done", look } }));
        say(look.checked ? (look.summary ?? "Descrierea reclamei a venit.") : (look.note ?? "Niciun cadru nu a fost trimis."), false);
      } catch (e) {
        if (isMissingRoute(e)) {
          setAssist(false);
          setLooks((m) => {
            const next = { ...m };
            delete next[sale.sale_id];
            return next;
          });
          return;
        }
        setLooks((m) => ({ ...m, [sale.sale_id]: { state: "failed", message: errText(e) } }));
      }
    },

    /** Resolves to null when saved, else the server's words. */
    setPrice: async (song: RulesSong, base: number | null): Promise<string | null> => {
      const r = await write(`price:${song.song_id}`, () => source.setSong(song.song_id, { price_base: base }));
      if (!r.ok) {
        say(`Prețul nu s-a salvat: ${r.message}`);
        return r.message;
      }
      say(base === null ? `${song.title}: prețul vine din grilă` : `${song.title}: ${fmtMoney(base, "EUR")}`);
      return null;
    },

    /** Resolves true when the brand is off the list. */
    removeBrand: async (row: BrandRule): Promise<boolean> => {
      if (!artist) return false;
      const r = await write(`brand:${row.brand}`, () => source.removeBrand(row, artist));
      say(r.ok ? `${row.brand} nu mai este pe lista ta` : `Nu am putut scoate ${row.brand} din listă: ${r.message}`);
      return r.ok;
    },

    /** Resolves "gone" when the card leaves the queue, "kept" when it stays. */
    decide: async (sale: PendingSale, decision: "approve" | "refuse", remember: boolean): Promise<"gone" | "kept"> => {
      if (!artist) return "kept";
      const key = `sale:${sale.sale_id}`;
      const name = sale.customer_name ?? "client";
      const keep = remember && canRemember(sale);
      mark(key, true);
      try {
        const r = await source.decide(sale.sale_id, decision, keep, artist);
        setPending((all) => (all ?? []).filter((p) => p.sale_id !== sale.sale_id));
        const approved = r.status === "draft_issued";
        const draft = approved && r.licence_id ? ` Draft de licență emis: ${r.licence_id}.` : "";
        const brand = keep && sale.customer_name ? ` Brandul ${sale.customer_name} e ${approved ? "validat" : "blocat"} pentru piesele tale.` : "";
        if (r.by === null || r.by === "artist") {
          say(`${approved ? "Ai aprobat" : "Ai refuzat"} cererea.${brand}${draft}`);
        } else {
          const who = r.by_label ? ` A decis: ${r.by_label}.` : byLabel(r.by) ? ` ${byLabel(r.by)}.` : "";
          say(`Cererea de la ${name} a fost ${approved ? "aprobată" : "refuzată"}.${who}${brand}${draft}`);
        }
        if (keep) await loadRules();
        return "gone";
      } catch (e) {
        if (e instanceof ArtistApiError && e.status === 409 && e.code === "rule_now_refused") {
          setRuleNowRefused((s) => new Set(s).add(sale.sale_id));
          say(e.message);
          return "kept";
        }
        if (e instanceof ArtistApiError && e.status === 409 && e.code === "not_waiting") {
          setPending((all) => (all ?? []).filter((p) => p.sale_id !== sale.sale_id));
          say("Cererea a fost deja decisă.");
          return "gone";
        }
        // any other 409 (a brand blocked since the request came in, ...): the card stays and the server says why
        if (e instanceof ArtistApiError && e.status === 409) {
          say(e.message);
          return "kept";
        }
        say(`Decizia nu a ajuns la server: ${errText(e)}`);
        return "kept";
      } finally {
        mark(key, false);
      }
    },
  };
}
type Artist = ReturnType<typeof useArtist>;

/* ---------------------------------------------------------------- header */

function ArtistPicker({ artists, value, onChange, loading }: { artists: string[]; value: string | null; onChange: (a: string) => void; loading: boolean }) {
  // an artist from the address stays selectable even when the catalogue does not name it
  const options = value && !artists.includes(value) ? [value, ...artists] : artists;
  return (
    <div className="ac-picker">
      <label htmlFor="ac-artist" className="ac-picker-label">
        Artistul
      </label>
      <span className="cn-select">
        <select id="ac-artist" value={value ?? ""} disabled={options.length === 0} aria-describedby="ac-artist-note" onChange={(e) => e.target.value && onChange(e.target.value)}>
          {!value && <option value="">{loading ? "Încărcăm artiștii" : "Alege un artist"}</option>}
          {options.map((a) => (
            <option key={a} value={a}>
              {a}
            </option>
          ))}
        </select>
      </span>
      <p id="ac-artist-note" className="ac-muted">
        O vedere filtrată, nu o autentificare.
      </p>
    </div>
  );
}

function Stats({ queue, today }: { queue: PendingSale[] | null; today: Today | null }) {
  const n = (v: number, one: string, few: string, many: string) => (
    <>
      <span className="ac-stat-n">{fmtInt(v)}</span> {plural(v, one, few, many)}
    </>
  );
  const mine = today?.forArtist ? today : null;
  const tiles: { k: string; v: ReactNode }[] = [];
  if (queue) tiles.push({ k: "Așteaptă acum", v: n(queue.length, "cerere", "cereri", "de cereri") });
  if (mine?.issued != null) tiles.push({ k: "Drafturi emise azi", v: <span className="ac-stat-n">{fmtInt(mine.issued)}</span> });
  if (mine?.refused_by_rules != null) tiles.push({ k: "Refuzate de regulile tale azi", v: n(mine.refused_by_rules, "cerere", "cereri", "de cereri") });
  if (mine?.refused_by_decision != null) tiles.push({ k: "Refuzate de tine sau de casa de discuri azi", v: n(mine.refused_by_decision, "cerere", "cereri", "de cereri") });
  if (mine?.issued_total)
    tiles.push({
      k: "Valoarea drafturilor de azi",
      v: (
        <>
          <span className="ac-stat-n">{fmtMoney(mine.issued_total.amount, mine.issued_total.currency)}</span>
        </>
      ),
    });
  return (
    <div className="ac-figures">
      {tiles.length > 0 && (
        <dl className="ac-stats">
          {tiles.map((t) => (
            <div key={t.k}>
              <dt>{t.k}</dt>
              <dd>{t.v}</dd>
            </div>
          ))}
        </dl>
      )}
      {today && !today.forArtist && <p className="ac-muted">Cifrele de azi pe artist nu vin încă de la server.</p>}
    </div>
  );
}

/* ---------------------------------------------------------------- the requests that wait */

function RequestCard({ a, sale, onGone }: { a: Artist; sale: PendingSale; onGone: () => void }) {
  const [remember, setRemember] = useState(false);
  const id = useId();
  const use = describeUse(sale);
  const waiting = waitingFor(sale.created_at);
  const at = hourOf(sale.created_at);
  const busy = a.busy.has(`sale:${sale.sale_id}`);
  const refusedNow = sale.rule_now === "refused" || a.ruleNowRefused.has(sale.sale_id);
  const src = sale.video_url ?? (sale.video_path ? mediaUrl(sale.video_path) : null);
  // the brand can be remembered only for a request from an account that waits for more than a rights check
  const tick = canRemember(sale) && sale.customer_name !== null;
  const on = tick && remember;
  const decide = async (kind: "approve" | "refuse") => {
    if ((await a.decide(sale, kind, on)) === "gone") onGone();
  };
  const look = a.looks[sale.sale_id];
  const warning = look?.state === "done" && look.look.checked ? look.look.warning : null;
  return (
    <article className="ac-req panel" aria-labelledby={`${id}-who`}>
      <figure className="ac-req-clip">
        {src ? (
          <ClipPlayer src={src} title="Montajul clientului" autoPlay />
        ) : (
          <div className="ac-req-noclip">
            <p>Fără montaj încă</p>
          </div>
        )}
        <figcaption className="ac-muted">Montajul clientului</figcaption>
      </figure>
      <div className="ac-req-body">
        <div>
          <p className="ac-req-top">
            <span className="ac-pill">
              <Mark mode="approval" />
              {a.label(sale.category)}
            </span>
            {(at || waiting) && (
              <span className="ac-muted">
                {[at ? `cerută la ${at}` : null, waiting].filter(Boolean).join(" · ")}
              </span>
            )}
          </p>
          <h3 className="ac-req-who" id={`${id}-who`}>
            {sale.customer_name ?? "Client"}
          </h3>
          <p className="ac-muted">
            {kindLabel(sale.customer_kind)} · vrea piesa <strong>{a.title(sale.song_id)}</strong>
          </p>
        </div>
        <dl className="ac-facts">
          {use && (
            <div>
              <dt>Folosire</dt>
              <dd>{use}</dd>
            </div>
          )}
          <div>
            <dt>Preț</dt>
            <dd>{sale.price ? <><strong className="ac-num">{fmtMoney(sale.price.amount, sale.price.currency)}</strong></> : "Fără preț încă"}</dd>
          </div>
        </dl>
        <div className="ac-why">
          <p className="ac-why-label">De ce așteaptă</p>
          <p>
            {sale.wait_rule === "approval"
              ? `Regula ta pentru ${lowerFirst(a.label(sale.category))} este „Doar cu acord”, așa că cererea te așteaptă.`
              : sale.pending_reason ?? "Regula ta cere acordul tău pentru această categorie."}
          </p>
        </div>
        {refusedNow && (
          <p className="ac-req-now" id={`${id}-now`}>
            <Mark mode="refused" />
            <span>Regula ta pentru această categorie este acum Niciodată. Cererea se poate doar refuza.</span>
          </p>
        )}
        {a.assist !== false && <AdLookBlock a={a} sale={sale} look={look} />}
        {tick && (
          <div className="ac-check">
            <input id={`${id}-tick`} type="checkbox" checked={remember} disabled={busy} aria-describedby={`${id}-tick-note`} onChange={(e) => setRemember(e.target.checked)} />
            <label htmlFor={`${id}-tick`}>
              Ține minte pentru {sale.customer_name}
              <span className="ac-check-note" id={`${id}-tick-note`}>
                Dacă aprobi, {sale.customer_name} primește de acum piesele tale fără să te mai întrebe, în toate categoriile pe „Doar cu acord”. Dacă
                refuzi, nu mai primește nicio piesă a ta. „Niciodată” rămâne refuz.
              </span>
            </label>
          </div>
        )}
        {warning && <p className="ac-look-warn">{warning}</p>}
        <div className="ac-req-actions">
          <button
            type="button"
            className="btn btn-primary"
            disabled={busy || refusedNow}
            aria-describedby={refusedNow ? `${id}-now` : undefined}
            onClick={() => void decide("approve")}
          >
            {on ? "Aprobă și validează brandul" : "Aprobă"}
          </button>
          <button type="button" className="btn btn-secondary" disabled={busy} onClick={() => void decide("refuse")}>
            {on ? "Refuză și blochează brandul" : "Refuză"}
          </button>
        </div>
        {!refusedNow && <p className="ac-req-after">„Aprobă” emite pe loc draftul de licență pentru {sale.customer_name ?? "acest client"}.</p>}
      </div>
    </article>
  );
}

/** "Ce vede Claude în reclamă": asked only when the artist presses, then kept on the card for the session. */
function AdLookBlock({ a, sale, look }: { a: Artist; sale: PendingSale; look: Look | undefined }) {
  const ask = () => void a.lookAtAd(sale);
  if (!look) {
    return (
      <button type="button" className="ac-link ac-look-ask" onClick={ask}>
        Ce vede Claude în reclamă
      </button>
    );
  }
  if (look.state === "busy") {
    return (
      <p className="ac-look-busy" role="status">
        <Busy /> {a.example ? "Citim reclama (exemplu, fără model)" : "Claude se uită la reclamă"}
      </p>
    );
  }
  if (look.state === "failed") {
    return (
      <div className="ac-look">
        <p className="ac-look-error" role="alert">
          {look.message}
        </p>
        <button type="button" className="ac-link" onClick={ask}>
          Încearcă din nou
        </button>
      </div>
    );
  }
  const l = look.look;
  return (
    <div className="ac-look" role="group" aria-label="Ce vede Claude în reclamă">
      <p className="ac-look-label">Ce vede Claude în reclamă</p>
      {l.checked ? (
        <>
          {l.summary && <p>{l.summary}</p>}
          {l.fits_declared === true && <p className="ac-look-fit">Se potrivește cu categoria cerută: {lowerFirst(l.declared_category ?? a.label(sale.category))}.</p>}
          {l.fits_declared === false && (
            <p className="ac-look-fit ac-look-fit--off">Nu se potrivește cu categoria cerută. Uită-te la montaj înainte să decizi.</p>
          )}
          {l.seen_categories.length > 0 && <p>Categorii sensibile văzute: {l.seen_categories.join(", ")}</p>}
          {!l.summary && l.seen_categories.length === 0 && <p>Nicio descriere pentru această reclamă.</p>}
        </>
      ) : (
        <p>{l.note ?? "Niciun cadru nu a fost trimis."}</p>
      )}
      <p className="ac-look-by">{byModel(l.written_by) ? "Descriere scrisă de Claude din cadrele reclamei." : "Descriere de exemplu, scrisă fără model."}</p>
    </div>
  );
}

function Waiting({ a, queue }: { a: Artist; queue: PendingSale[] | null }) {
  const headRef = useRef<HTMLHeadingElement>(null);
  const first = queue?.[0];
  return (
    <section className="ac-now" aria-labelledby="ac-now-h">
      <div className="ac-now-head">
        <h2 id="ac-now-h" ref={headRef} tabIndex={-1} className="ac-h2">
          {queue === null ? "Citim cererile" : first ? "Așteaptă acordul tău" : "Nicio cerere nu așteaptă"}
        </h2>
        {queue && queue.length > 1 && (
          <p className="ac-muted">Urmează: {queue.slice(1).map((q) => `${q.customer_name ?? "client"} (${a.label(q.category)})`).join(", ")}</p>
        )}
      </div>
      {first ? (
        <RequestCard key={first.sale_id} a={a} sale={first} onGone={() => headRef.current?.focus()} />
      ) : queue ? (
        <p className="ac-done panel">
          <Mark mode="auto" />
          Cererile noi care cer acordul tău apar aici.
        </p>
      ) : null}
    </section>
  );
}

/* ---------------------------------------------------------------- the songs */

function PriceField({ a, song }: { a: Artist; song: RulesSong }) {
  const own = song.price.source === "artist";
  const stored = own && song.price.base !== null ? String(song.price.base) : "";
  const [text, setText] = useState(stored);
  const [error, setError] = useState<string | null>(null);
  const id = useId();
  useEffect(() => {
    setText(stored);
    setError(null);
  }, [stored, song.song_id]);

  const commit = async () => {
    const v = parsePrice(text);
    if (v === undefined) {
      setError(`Scrie un număr întreg între ${PRICE_MIN} și ${fmtInt(PRICE_MAX)} EUR, sau lasă gol pentru grilă.`);
      return;
    }
    if (v === (own ? song.price.base : null)) {
      setError(null);
      return;
    }
    const failed = await a.setPrice(song, v);
    // a failed save never leaves the refused number beside the grid: the box goes back to what the server keeps
    if (failed) setText(stored);
    setError(failed);
  };

  const described = [error ? `${id}-err` : null, `${id}-ref`].filter(Boolean).join(" ");
  return (
    <div className="ac-price">
      <label className="ac-price-label" htmlFor={`${id}-in`}>
        Prețul tău pentru {song.title}
      </label>
      <div className="ac-price-row">
        <span className="ac-price-input">
          <input
            id={`${id}-in`}
            className="input"
            inputMode="numeric"
            autoComplete="off"
            value={text}
            aria-invalid={error !== null}
            aria-describedby={described}
            onChange={(e) => {
              setText(e.target.value);
              setError(null);
            }}
            onFocus={() => a.hold("price", true)}
            onBlur={() => {
              a.hold("price", false);
              void commit();
            }}
            onKeyDown={(e) => {
              if (e.key === "Enter") void commit();
            }}
          />
          <span className="ac-price-unit">EUR</span>
        </span>
        {own ? (
          <button type="button" className="ac-link" onClick={() => void a.setPrice(song, null)}>
            Înapoi la grilă
          </button>
        ) : (
          song.price.base !== null && <span className="ac-price-grid">Grila: {fmtMoney(song.price.base, song.price.currency)}</span>
        )}
      </div>
      {error && (
        <p id={`${id}-err`} className="ac-price-error" role="alert">
          {error}
        </p>
      )}
      <p id={`${id}-ref`} className="ac-price-ref">
        Prețul pentru un brand local: un video, o platformă, organic, în România, trei luni. Restul grilei pornește de la el. Între {PRICE_MIN} și {fmtInt(PRICE_MAX)} EUR; gol, prețul vine din grilă.
      </p>
    </div>
  );
}

/** "tu" when the artist set it here, "casa de discuri" when the label did. */
function whoSet(row: BrandRule): string {
  if (row.by === "artist") return "tu";
  if (row.by === "label") return "casa de discuri";
  return row.by_label ?? "—";
}

function BrandRow({ a, row }: { a: Artist; row: BrandRule }) {
  const [asking, setAsking] = useState(false);
  const askRef = useRef<HTMLButtonElement>(null);
  const openRef = useRef<HTMLButtonElement>(null);
  const backTo = useRef(false);
  const busy = a.busy.has(`brand:${row.brand}`);
  useEffect(() => {
    if (asking) askRef.current?.focus();
    else if (backTo.current) openRef.current?.focus();
    backTo.current = false;
  }, [asking]);
  const cancel = () => {
    backTo.current = true;
    setAsking(false);
  };
  const approved = row.status === "approved";
  return (
    <tr className={`ac-brand ac-brand--${row.status}`}>
      <th scope="row" data-label="Brand">
        {row.brand}
      </th>
      <td data-label="Stare">
        <span className="ac-state">
          <Mark mode={approved ? "auto" : "refused"} />
          {approved ? "Validat" : "Blocat"}
        </span>
      </td>
      <td data-label="De cine">{whoSet(row)}</td>
      <td data-label="Când">{whenOf(row.updated_at)}</td>
      <td className="ac-brand-act">
        {asking ? (
          <span
            className="ac-brand-ask"
            role="group"
            aria-label={`Scoți ${row.brand} din listă?`}
            onKeyDown={(e) => {
              if (e.key === "Escape") {
                e.preventDefault();
                cancel();
              }
            }}
          >
            <span className="ac-brand-ask-q">Scoți {row.brand} din listă?</span>
            <button
              ref={askRef}
              type="button"
              className="btn btn-secondary"
              disabled={busy}
              onClick={async () => {
                if (!(await a.removeBrand(row))) cancel();
              }}
            >
              Scoate
            </button>
            <button type="button" className="btn btn-secondary" disabled={busy} onClick={cancel}>
              Renunță
            </button>
          </span>
        ) : (
          <button ref={openRef} type="button" className="ac-link" aria-label={`Scoate ${row.brand} din listă`} onClick={() => setAsking(true)}>
            Scoate din listă
          </button>
        )}
      </td>
    </tr>
  );
}

/** One list for this artist: the brands validated or blocked from a request card ("Ține minte"). */
function Brands({ a, rows }: { a: Artist; rows: BrandRule[] }) {
  const sorted = [...rows].sort((x, y) => (y.updated_at ?? "").localeCompare(x.updated_at ?? "") || x.brand.localeCompare(y.brand, "ro"));
  return (
    <section className="ac-brands panel" aria-labelledby="ac-brands-h">
      <div>
        <h2 className="ac-h2" id="ac-brands-h">
          Branduri validate și blocate
        </h2>
        <p className="ac-muted ac-brands-sub">
          Un brand validat primește pe loc piesele tale și în categoriile pe „Doar cu acord”. Nu trece peste „Niciodată”, peste verificarea drepturilor sau
          peste limita pentru campanii mari. Un brand blocat nu primește nicio piesă a ta.
        </p>
      </div>
      {sorted.length === 0 ? (
        <p className="ac-empty">Niciun brand încă. Un brand ajunge aici când bifezi „Ține minte” pe o cerere.</p>
      ) : (
        <table className="ac-brand-table">
          <thead>
            <tr>
              <th scope="col">Brand</th>
              <th scope="col">Stare</th>
              <th scope="col">De cine</th>
              <th scope="col">Când</th>
              <th scope="col">
                <span className="visually-hidden">Acțiune</span>
              </th>
            </tr>
          </thead>
          <tbody>
            {sorted.map((row) => (
              <BrandRow key={`${row.account_id ?? row.brand}-${row.scope ?? ""}`} a={a} row={row} />
            ))}
          </tbody>
        </table>
      )}
    </section>
  );
}

function UndoBar({ a }: { a: Artist }) {
  const u = a.undo;
  if (!u) return null;
  const leave = (e: FocusEvent<HTMLDivElement>) => {
    if (!(e.relatedTarget instanceof Node && e.currentTarget.contains(e.relatedTarget))) a.pauseUndo(false);
  };
  return (
    <div className="ac-undo" onMouseEnter={() => a.pauseUndo(true)} onMouseLeave={() => a.pauseUndo(false)} onFocus={() => a.pauseUndo(true)} onBlur={leave}>
      <p className="ac-undo-text">{u.text}</p>
      <button type="button" className="ac-undo-btn" disabled={u.running} onClick={() => void a.undoLast()}>
        {u.running ? "Anulăm" : "Anulează"}
      </button>
      {!u.running && (
        <span className="ac-undo-left">
          <span className="visually-hidden">încă </span>
          {u.left} s
        </span>
      )}
    </div>
  );
}

function CopyAll({ a, song, mine, cats }: { a: Artist; song: RulesSong; mine: RulesSong[]; cats: Category[] }) {
  const [asking, setAsking] = useState(false);
  const askRef = useRef<HTMLButtonElement>(null);
  const openRef = useRef<HTMLButtonElement>(null);
  const backTo = useRef(false);
  const id = useId();
  const others = mine.filter((s) => s.song_id !== song.song_id);
  const differ = others.filter((s) => cats.some((c) => modeOf(s, c.id) !== modeOf(song, c.id))).length;

  useEffect(() => {
    if (asking) askRef.current?.focus();
    else if (backTo.current) openRef.current?.focus();
    backTo.current = false;
  }, [asking]);

  const close = () => {
    backTo.current = true;
    setAsking(false);
  };

  if (!asking) {
    return (
      <div className="ac-copy">
        <button ref={openRef} type="button" className="btn btn-secondary" disabled={others.length === 0} aria-describedby={`${id}-what`} onClick={() => setAsking(true)}>
          Aplică aceste reguli la toate piesele mele
        </button>
        <p className="ac-muted" id={`${id}-what`}>
          Copiază regulile pe categorii, nu prețul.
        </p>
      </div>
    );
  }
  return (
    <div
      className="ac-ask ac-copy-ask"
      role="group"
      aria-labelledby={`${id}-t`}
      aria-describedby={`${id}-x`}
      onKeyDown={(e) => {
        if (e.key === "Escape") {
          e.preventDefault();
          close();
        }
      }}
    >
      <p className="ac-ask-title" id={`${id}-t`}>
        Copiezi regulile piesei {song.title} la celelalte {songsWord(others.length)} ale tale
      </p>
      <p className="ac-ask-text" id={`${id}-x`}>
        Doar regulile pe categorii, nu prețul.{" "}
        {differ > 0 ? `${songsWord(differ)} ${differ === 1 ? "are" : "au"} acum alte reguli și le ${differ === 1 ? "pierde" : "pierd"}.` : "Toate au deja aceleași reguli."} Poți
        anula {UNDO_S} secunde după.
      </p>
      <div className="ac-ask-btns">
        <button
          ref={askRef}
          type="button"
          className="btn btn-primary"
          onClick={() => {
            close();
            void a.copyToAll(song, cats);
          }}
        >
          Copiază la toate
        </button>
        <button type="button" className="btn btn-secondary" onClick={close}>
          Renunță
        </button>
      </div>
    </div>
  );
}

const ASSIST_MAX = 400;
const ASSIST_NEAR = 320;

/** One proposed change in the board's words and shapes: "Pariuri: Doar cu acord → Niciodată, la 12 piese". */
function ChangeRow({ c }: { c: ProposedChange }) {
  return (
    <li className="ac-proposal-row">
      <span className="ac-proposal-cat">{c.label}:</span>
      <span className="ac-proposal-modes">
        <Mark mode={c.from} />
        {c.from === "mixed" ? "reguli diferite" : MODE_LABEL[c.from]}
        <span aria-hidden="true">→</span>
        <span className="visually-hidden">devine</span>
        <Mark mode={c.to} />
        {MODE_LABEL[c.to]}
      </span>
      {c.songs !== null && <span className="ac-proposal-songs">la {songsWord(c.songs)}</span>}
    </li>
  );
}

/** "Spune regulile în cuvintele tale": the model reads the artist's words and proposes changes for all their songs.
 *  Nothing changes until "Aplică schimbările", which saves in one write and offers the board's undo. */
function AssistRules({ a }: { a: Artist }) {
  const id = useId();
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [answer, setAnswer] = useState<{ proposal: RulesProposal } | { message: string } | null>(null);
  const [applying, setApplying] = useState(false);
  const running = useRef(false);
  const again = useRef<string | null>(null);
  const alive = useRef(true);
  const focusTo = useRef<"proposal" | "text" | "head" | null>(null);
  const headRef = useRef<HTMLHeadingElement>(null);
  const propRef = useRef<HTMLHeadingElement>(null);
  const areaRef = useRef<HTMLTextAreaElement>(null);

  useEffect(
    () => () => {
      alive.current = false;
    },
    [],
  );

  useEffect(() => {
    const to = focusTo.current;
    focusTo.current = null;
    if (to === "proposal") propRef.current?.focus();
    else if (to === "text") areaRef.current?.focus();
    else if (to === "head") headRef.current?.focus();
  }, [answer]);

  // one request at a time: a second one waits for the first, then asks with the latest words
  const run = async (words: string) => {
    if (running.current) {
      again.current = words;
      return;
    }
    running.current = true;
    setBusy(true);
    setAnswer(null);
    let next: string | null = words;
    while (next !== null) {
      again.current = null;
      const r = await a.proposeRules(next);
      if (!alive.current) return;
      next = again.current;
      if (next !== null) continue;
      if (r.ok) {
        focusTo.current = "proposal";
        setAnswer({ proposal: r.proposal });
        const n = r.proposal.changes.length;
        a.say(`Propunere: ${r.proposal.summary ?? `${n} ${plural(n, "schimbare", "schimbări", "de schimbări")}`}`, false);
      } else if ("message" in r) {
        setAnswer({ message: r.message });
      }
    }
    running.current = false;
    setBusy(false);
  };

  const submit = () => {
    const words = text.trim();
    if (words) void run(words);
  };

  const dismiss = () => {
    focusTo.current = "text";
    setAnswer(null);
  };

  const apply = async (changes: ProposedChange[]) => {
    setApplying(true);
    const ok = await a.applyChanges(changes);
    if (!alive.current) return;
    setApplying(false);
    if (ok) {
      focusTo.current = "head";
      setAnswer(null);
    }
  };

  if (a.assist === false) return null;
  const near = text.length >= ASSIST_NEAR;
  const p = answer && "proposal" in answer ? answer.proposal : null;
  return (
    <section className="ac-assist panel" aria-labelledby={`${id}-h`}>
      <h3 className="ac-assist-h" id={`${id}-h`} ref={headRef} tabIndex={-1}>
        Spune regulile în cuvintele tale
      </h3>
      <form
        className="ac-assist-form"
        onSubmit={(e) => {
          e.preventDefault();
          submit();
        }}
      >
        <label className="ac-assist-label" htmlFor={`${id}-t`}>
          Scrie cum vrei să fie folosite piesele tale
        </label>
        <textarea
          ref={areaRef}
          id={`${id}-t`}
          className="input ac-assist-text"
          rows={3}
          maxLength={ASSIST_MAX}
          placeholder="De pildă: Fără pariuri și fără politică. Alcoolul doar cu acordul meu. Cafenelele pot folosi orice."
          value={text}
          aria-describedby={near ? `${id}-ex ${id}-n` : `${id}-ex`}
          onChange={(e) => setText(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter" && (e.metaKey || e.ctrlKey)) {
              e.preventDefault();
              submit();
            }
          }}
        />
        <div className="ac-assist-row">
          <p className="ac-assist-ex" id={`${id}-ex`}>
            Se aplică la toate piesele tale. Întâi vezi propunerea; nimic nu se schimbă până nu apeși „Aplică schimbările”.
          </p>
          {near && (
            <p className="ac-assist-count" id={`${id}-n`}>
              {text.length} din {ASSIST_MAX} de caractere
            </p>
          )}
          <button type="submit" className="btn btn-secondary" disabled={busy || text.trim() === ""}>
            Propune schimbările
          </button>
        </div>
      </form>

      {busy && (
        <p className="ac-assist-busy" role="status">
          <Busy /> {a.example ? "Citim ce ai scris (fără model)" : "Claude citește ce ai scris"}
        </p>
      )}
      {answer && "message" in answer && (
        <p className="ac-assist-error" role="alert">
          {answer.message}
        </p>
      )}
      {p && (
        <div
          className="ac-proposal"
          role="group"
          aria-labelledby={`${id}-p`}
          onKeyDown={(e) => {
            if (e.key === "Escape") {
              e.preventDefault();
              dismiss();
            }
          }}
        >
          <h4 className="ac-proposal-h" id={`${id}-p`} ref={propRef} tabIndex={-1}>
            Propunerea pentru piesele tale
          </h4>
          {p.summary && <p className="ac-proposal-sum">{p.summary}</p>}
          {p.changes.length > 0 && (
            <ul className="ac-proposal-list">
              {p.changes.map((c) => (
                <ChangeRow key={c.category} c={c} />
              ))}
            </ul>
          )}
          {p.unclear.length > 0 && <p className="ac-proposal-unclear">Nu am înțeles: {p.unclear.map((u) => `„${u}”`).join(", ")}</p>}
          <p className="ac-proposal-by">
            {byModel(p.written_by) ? "Propunere scrisă de Claude." : "Propunere de exemplu, scrisă fără model."} Nimic nu se schimbă până nu apeși Aplică.
          </p>
          <div className="ac-ask-btns">
            {p.changes.length > 0 && (
              <button type="button" className="btn btn-primary" disabled={applying} onClick={() => void apply(p.changes)}>
                {applying ? "Aplicăm schimbările" : "Aplică schimbările"}
              </button>
            )}
            <button type="button" className="btn btn-secondary" disabled={applying} onClick={dismiss}>
              Renunță
            </button>
          </div>
        </div>
      )}
    </section>
  );
}

function Songs({ a, rules, artist, mine, selected, onSelect }: { a: Artist; rules: Rules; artist: string; mine: RulesSong[]; selected: string; onSelect: (id: string) => void }) {
  const song = mine.find((s) => s.song_id === selected) ?? null;
  const id = song ? song.song_id : "all";
  const cats = rules.categories;
  const total = useMemo(() => {
    const t: Record<Mode, number> = { auto: 0, approval: 0, refused: 0 };
    for (const s of mine) {
      const c = countModes(s, cats);
      t.auto += c.auto;
      t.approval += c.approval;
      t.refused += c.refused;
    }
    return t;
  }, [mine, cats]);
  const usual = useMemo(() => usualModes(mine, cats), [mine, cats]);
  const paging = useSongPaging(mine, id);
  const holdBoard = useCallback((held: boolean) => a.hold("board", held), [a.hold]);

  const askAll = useCallback(
    (cat: Category, to: Mode, from: Mode | "mixed"): MoveQuestion => {
      const n = mine.length;
      const split = splitFor(mine, cat.id);
      const lose = n - split[to];
      const text =
        from === "mixed"
          ? `Acum: ${splitText(split)}. Toate trec pe ${MODE_LABEL[to]}${lose > 0 ? `; ${lose} ${lose === 1 ? "are altă regulă și o pierde" : "au altă regulă și o pierd"}` : ""}.`
          : `Toate trec din ${MODE_LABEL[from]} pe ${MODE_LABEL[to]}.`;
      return { title: `Schimbi regula pentru ${cat.label} la ${songsWord(n)}.`, text, yes: "Schimbă la toate" };
    },
    [mine],
  );
  const askAllMany = useCallback(
    (cs: Category[], what: string, to: Mode, from: Mode | "mixed"): MoveQuestion => {
      const n = mine.length;
      const text =
        from === "mixed"
          ? `Piesele tale au acum reguli diferite la ${cs.length === 1 ? "această categorie" : "aceste categorii"}. Toate trec pe ${MODE_LABEL[to]}.`
          : `Toate trec din ${MODE_LABEL[from]} pe ${MODE_LABEL[to]}.`;
      return { title: `Schimbi regula pentru ${what} la ${songsWord(n)}.`, text, yes: "Schimbă la toate" };
    },
    [mine],
  );
  const splitOf = useCallback((cat: string) => splitText(splitFor(mine, cat)), [mine]);

  return (
    <section className="ac-songs" aria-labelledby="ac-songs-h">
      <h2 className="ac-h2" id="ac-songs-h">
        Piesele tale
      </h2>
      {mine.length === 0 ? (
        <p className="ac-down panel">Nicio piesă cu {artist} în catalog. Alege alt artist de sus.</p>
      ) : (
        <>
        <AssistRules a={a} />
        <div className="ac-grid">
          <SongList
            page={paging.page}
            query={paging.query}
            onQuery={paging.setQuery}
            onPage={paging.go}
            selected={id}
            onSelect={onSelect}
            cats={cats}
            usual={usual}
            allCount={mine.length}
            allMeter={total}
          />

          <section className="ac-detail pane" aria-label={song ? `Regulile piesei ${song.title}` : "Regulile pentru toate piesele mele"}>
            <div className="ac-detail-head">
              <h2 className="ac-h2">{song ? song.title : "Toate piesele mele"}</h2>
              <p className="ac-muted">
                {song
                  ? [song.artist, rightsWords(song.rights), song.rights && song.rights !== "clear" ? "nu apare în oferta pentru clienți" : null].filter(Boolean).join(" · ")
                  : `O regulă mutată aici se schimbă la toate cele ${songsWord(mine.length)} ale tale. Te întrebăm înainte.`}
              </p>
            </div>

            {song && <PriceField a={a} song={song} />}

            {song ? (
              <Board
                scope={song.song_id}
                label={song.title}
                cats={cats}
                modeOf={(c) => modeOf(song, c)}
                onMove={(c, m) => a.moveSong(song, c, m)}
                groups={a.groups}
                sensitiveFirst
                onMoveMany={(cs, m, what) => a.moveSongMany(song, cs, m, what)}
                onHold={holdBoard}
              />
            ) : (
              <Board
                scope="all"
                label="toate piesele mele"
                cats={cats}
                modeOf={(c) => modeForAll(mine, c)}
                onMove={(c, m) => a.moveAll(c, m)}
                confirmMove={askAll}
                groups={a.groups}
                onMoveMany={(cs, m, what) => a.moveAllMany(cs, m, what)}
                confirmMoveMany={askAllMany}
                splitOf={splitOf}
                onHold={holdBoard}
              />
            )}

            <UndoBar a={a} />

            {song && mine.length > 1 && <CopyAll key={song.song_id} a={a} song={song} mine={mine} cats={cats} />}
          </section>
        </div>
        </>
      )}
    </section>
  );
}

/* ---------------------------------------------------------------- the page */

export default function ArtistConsole() {
  const mock = useMemo(readMockFlag, []);
  const source = useMemo<ArtistSource>(() => {
    if (!mock) return artistApiSource;
    const example = createArtistMockSource();
    return readParam("mockfail") === "1" ? failingMoves(example) : example;
  }, [mock]);
  const addr = useAddress();
  const artist = addr.artist;
  const a = useArtist(source, artist, mock);

  const artists = a.catalogue?.artists ?? (a.rules ? artistsIn(a.rules.songs) : []);
  const mine = useMemo(() => (a.rules && artist ? songsOf(a.rules.songs, artist) : []), [a.rules, artist]);
  const myBrands = useMemo(() => (a.rules && artist ? brandsOf(a.rules.brands, mine, artist) : []), [a.rules, mine, artist]);

  // no artist in the address: the page opens on the artist with the most songs
  const top = a.catalogue?.top ?? null;
  const setAddr = addr.set;
  useEffect(() => {
    if (!artist && top) setAddr({ artist: top, song: null }, true);
  }, [artist, top, setAddr]);

  const queue = useMemo(() => {
    if (!a.pending || !artist) return null;
    const creditOf = (p: PendingSale) => p.artist ?? a.rules?.songs.find((s) => s.song_id === p.song_id)?.artist ?? null;
    return a.pending.filter((p) => creditsInclude(creditOf(p), artist));
  }, [a.pending, a.rules, artist]);

  return (
    <main className="ac">
      <div className="ac-top">
        <ArtistPicker artists={artists} value={artist} loading={!a.catalogue} onChange={(v) => addr.set({ artist: v, song: null }, false)} />
        <Link className="ac-out" to={mock ? "/console?mock=1" : "/console"}>
          Consola casei de discuri
        </Link>
      </div>

      <header className="ac-head">
        <h1 className="ac-h1">Consola artistului{artist ? `: ${artist}` : ""}</h1>
        {/* No "Live" line while all is well: the page says something only when the data is an example or stale. */}
        {(mock || a.offline) && (
          <p className="ac-muted ac-live">
            <span className="ac-live-dot ac-live-dot--off" aria-hidden="true" />
            {mock ? "Date de exemplu, nu de la server" : "Fără legătură cu serverul. Încercăm din nou."}
          </p>
        )}
      </header>

      <Stats queue={queue} today={a.today} />

      <Waiting a={a} queue={queue} />

      {a.rules && artist ? (
        <Songs
          key={artist}
          a={a}
          rules={a.rules}
          artist={artist}
          mine={mine}
          selected={addr.song ?? "all"}
          onSelect={(id) => addr.set({ song: id === "all" ? null : id }, true)}
        />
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

      {a.rules && artist && <Brands a={a} rows={myBrands} />}

      {/* the line people see pops in and out; the one screen readers hear stays in the page so every change is read */}
      <p className={a.undo ? "ac-toast is-raised" : "ac-toast"} aria-hidden="true">
        {a.toast}
      </p>
      <p className="visually-hidden" role="status" aria-live="polite">
        {a.announce}
      </p>
    </main>
  );
}
