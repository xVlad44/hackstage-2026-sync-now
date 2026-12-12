// The rules of one song (or of all of one artist's songs) as a kanban board: one lane per mode. With category
// groups from the engine (GET /api/options -> category_groups) a lane holds one card per group that has categories
// in it ("5", or "2 din 9" when the group is split over lanes) and "Altele" as a plain card last; opening a group
// card shows its categories in that lane as indented rows. Without groups (an older engine) every category is its
// own card, as before.
//
// Anything on the board moves the same way: by dragging it with a mouse or pen to another lane (Pointer Events
// and lane rectangles, no HTML5 drag and drop, no library) or, since dragging must never be the only way
// (WCAG 2.5.7), by the press-to-move choices ("Mută la": a click, a tap or Enter on a category card, or on a group
// card's handle; arrow keys pick, Escape closes). A finger never starts a drag, so the page still scrolls under it.
// A group card moves all of that group's categories in its lane in one save. Moves are optimistic: the card sits
// in its new lane at once and goes back if the save fails (the page's message line says why). A board for many
// songs asks first, inside the card, naming how many songs change ("confirmMove"). "Diferă pe piese" holds
// categories that differ from song to song; it sits under the three lanes, each category says how the songs
// divide, and it is not a drop target. On a phone a flat lane shows its first six cards and "Arată toate". Open or
// closed is remembered for the session, per lane and group. Styles in artist.css (ac-lanes, ac-lane, ac-card,
// ac-gcard, ac-move, ac-ask, ac-ghost).

import { Fragment, useEffect, useLayoutEffect, useRef, useState } from "react";
import type { KeyboardEvent as ReactKeyboardEvent, PointerEvent as ReactPointerEvent } from "react";
import { createPortal } from "react-dom";
import { MODES } from "../artistData";
import type { Category, CategoryGroup, Mode } from "../artistData";
import { Mark } from "./parts";
import { plural } from "../words";

type LaneId = Mode | "mixed";

/** What each lane does to a request, said once under its name. */
const LANE_LINE: Record<Mode, string> = {
  auto: "Draftul de licență se emite pe loc, fără tine.",
  approval: "Cererea te așteaptă sus, la „Așteaptă acordul tău”.",
  refused: "Cererea e refuzată pe loc.",
};

/** How far (px) a pressed card must travel before it lifts: a shorter press is a click. */
const DRAG_START = 6;
/** On a phone a flat lane shows this many cards until "Arată toate" (CSS hides the rest at 900px and below). */
export const LANE_PREVIEW = 6;

/** What the board asks before a move that changes many songs. */
export interface MoveQuestion {
  title: string;
  text: string | null;
  yes: string;
}

interface Props {
  /** The song the board shows, or "all": a move still being saved belongs to it. */
  scope: string;
  label: string;
  cats: Category[];
  modeOf: (cat: string) => LaneId;
  /** Saves the move of one category. Resolves false when the save failed; the page has already said why. */
  onMove: (cat: string, mode: Mode) => Promise<boolean>;
  /** A question to answer before the move of one category, or null to move at once. */
  confirmMove?: (cat: Category, to: Mode, from: LaneId) => MoveQuestion | null;
  /** The groups, in display order; null or missing: the flat board. */
  groups?: CategoryGroup[] | null;
  /** The sensitive group first (the single-song view). */
  sensitiveFirst?: boolean;
  /** Saves the move of several categories in one save. `what` names them ("cele 5 categorii din Mâncare și băuturi"). */
  onMoveMany?: (cats: string[], mode: Mode, what: string) => Promise<boolean>;
  /** A question to answer before a group moves, or null to move at once. */
  confirmMoveMany?: (cats: Category[], what: string, to: Mode, from: LaneId) => MoveQuestion | null;
  /** Under a category in "Diferă pe piese": how the songs divide ("10 pe Doar cu acord, 2 pe Automat"). */
  splitOf?: (cat: string) => string | null;
  /** True while a drag, an open "Mută la" or a question is on the board: the page then waits to re-read the rules. */
  onHold?: (held: boolean) => void;
}

/** What moves: one category, or a group's categories in one lane. */
interface Item {
  key: string;
  label: string;
  cats: Category[];
  group: CategoryGroup | null;
}

interface Press {
  pointerId: number;
  item: Item;
  from: LaneId;
  x0: number;
  y0: number;
  offX: number;
  offY: number;
  w: number;
  started: boolean;
}

interface Lifted {
  item: Item;
  from: LaneId;
  w: number;
}

interface Asking {
  item: Item;
  to: Mode;
  q: MoveQuestion;
  /** "Categoriile: …" for a closed group card, whose categories are not on screen */
  names: string | null;
}

interface FocusAsk {
  key: string;
  n: number;
  /** only when the focus fell to the page (the card it was on went back to its lane) */
  ifLost?: boolean;
  /** where the lifted copy was let go: the card flies from there to its place */
  fly?: DOMRect | null;
  /** the first "Mută la" choice (or the question's first button) instead of the card */
  choice?: boolean;
}

type Slot = { kind: "group"; group: CategoryGroup; cats: Category[]; total: number } | { kind: "cat"; cat: Category };

const reducedMotion = () => window.matchMedia?.("(prefers-reduced-motion: reduce)").matches ?? false;
const cardSel = (key: string) => `[data-cat="${CSS.escape(key)}"]`;
const groupKey = (gid: string, lane: LaneId) => `g:${gid}:${lane}`;
const catItem = (c: Category): Item => ({ key: c.id, label: c.label, cats: [c], group: null });

/** "cele 5 categorii din Mâncare și băuturi", "categoria Cafea din Mâncare și băuturi", or the category's name. */
function whatOf(item: Item): string {
  if (!item.group) return item.label;
  const n = item.cats.length;
  if (n === 1) return `categoria ${item.cats[0]?.label ?? ""} din ${item.group.label}`;
  return `cele ${n} ${n < 20 ? "categorii" : "de categorii"} din ${item.group.label}`;
}

// open or closed, per lane and group, for the whole visit (the board remounts when the artist changes)
const OPEN_MEMORY = new Map<string, boolean>();

export function Board({ scope, label, cats, modeOf, onMove, confirmMove, groups, sensitiveFirst, onMoveMany, confirmMoveMany, splitOf, onHold }: Props) {
  const boardRef = useRef<HTMLDivElement>(null);
  const ghostRef = useRef<HTMLDivElement>(null);
  const press = useRef<Press | null>(null);
  const stopPress = useRef<(() => void) | null>(null);
  const pointer = useRef({ x: 0, y: 0 });
  const overRef = useRef<Mode | null>(null);
  const swallowClick = useRef(false);
  const seq = useRef(0);

  const [saving, setSaving] = useState<Record<string, { mode: Mode; n: number }>>({});
  const [open, setOpen] = useState<string | null>(null);
  const [asking, setAsking] = useState<Asking | null>(null);
  const [lifted, setLifted] = useState<Lifted | null>(null);
  const [over, setOver] = useState<Mode | null>(null);
  const [focusAsk, setFocusAsk] = useState<FocusAsk | null>(null);
  const [expanded, setExpanded] = useState<Record<string, boolean>>({});
  const [recent, setRecent] = useState<string | null>(null);
  const [openGroups, setOpenGroups] = useState<Record<string, boolean>>(() => Object.fromEntries(OPEN_MEMORY));

  const keyOf = (cat: string) => `${scope}\u0000${cat}`;
  const modeNow = (cat: string): LaneId => saving[keyOf(cat)]?.mode ?? modeOf(cat);
  const ask = (a: Omit<FocusAsk, "n">) => setFocusAsk({ ...a, n: ++seq.current });

  const grouped = Boolean(groups && groups.length && onMoveMany);
  const byId = new Map(cats.map((c) => [c.id, c]));
  const ordered = grouped && groups ? (sensitiveFirst ? [...groups.filter((g) => g.sensitive), ...groups.filter((g) => !g.sensitive)] : groups) : [];
  const groupOf = new Map<string, CategoryGroup>();
  for (const g of ordered) for (const id of g.categories) if (!groupOf.has(id)) groupOf.set(id, g);

  const isGroupOpen = (lane: LaneId, g: CategoryGroup) => openGroups[`${lane}:${g.id}`] ?? g.sensitive;
  const setGroupOpen = (lane: LaneId, gid: string, value: boolean) => {
    OPEN_MEMORY.set(`${lane}:${gid}`, value);
    setOpenGroups((o) => ({ ...o, [`${lane}:${gid}`]: value }));
  };

  const lanes: { id: Mode; label: string; cats: Category[] }[] = MODES.map((m) => ({ id: m.id, label: m.label, cats: cats.filter((c) => modeNow(c.id) === m.id) }));
  const mixed = cats.filter((c) => modeNow(c.id) === "mixed");

  /** A lane's cards: one per group with categories here (in the groups' order), then the categories in no group. */
  const slotsOf = (laneCats: Category[]): Slot[] => {
    if (!grouped) return laneCats.map((cat) => ({ kind: "cat", cat }));
    const here = new Set(laneCats.map((c) => c.id));
    const out: Slot[] = [];
    for (const g of ordered) {
      const all = g.categories.filter((id) => byId.has(id));
      const inLane = all.filter((id) => here.has(id)).map((id) => byId.get(id) as Category);
      if (inLane.length) out.push({ kind: "group", group: g, cats: inLane, total: all.length });
    }
    for (const c of laneCats) if (!groupOf.has(c.id)) out.push({ kind: "cat", cat: c });
    return out;
  };

  // the page waits to re-read the rules while something is open or lifted here
  const held = open !== null || asking !== null || lifted !== null;
  useEffect(() => {
    onHold?.(held);
  }, [held, onHold]);
  useEffect(() => () => onHold?.(false), [onHold]);

  /* ---------- moving ---------- */

  const move = async (item: Item, to: Mode, fly: DOMRect | null) => {
    const keys = item.cats.map((c) => keyOf(c.id));
    const n = ++seq.current;
    setSaving((s) => {
      const next = { ...s };
      for (const k of keys) next[k] = { mode: to, n };
      return next;
    });
    setOpen(null);
    setAsking(null);
    // focus stays on what moved: the group's card in its new lane, or the category (its group opened there)
    let after = item.key;
    if (item.group) after = groupKey(item.group.id, to);
    else {
      const g = groupOf.get(item.key);
      if (g) setGroupOpen(to, g.id, true);
    }
    setRecent(after);
    ask({ key: after, fly });
    const ok = item.group && onMoveMany ? await onMoveMany(item.cats.map((c) => c.id), to, whatOf(item)) : await onMove(item.key, to);
    // the rules are read again by now: the card stays (saved) or goes back (refused); a later move of the same card wins
    setSaving((s) => {
      const rest = { ...s };
      let changed = false;
      for (const k of keys) {
        if (rest[k]?.n === n) {
          delete rest[k];
          changed = true;
        }
      }
      return changed ? rest : s;
    });
    if (!ok) ask({ key: item.key, ifLost: true });
  };

  /** A move from a click, a key or a drop: asks first when the page wants it to. */
  const tryMove = (item: Item, to: Mode, from: LaneId, fly: DOMRect | null) => {
    const first = item.cats[0];
    const q = item.group ? (confirmMoveMany?.(item.cats, whatOf(item), to, from) ?? null) : first ? (confirmMove?.(first, to, from) ?? null) : null;
    if (!q) {
      void move(item, to, fly);
      return;
    }
    const closed = item.group !== null && !isGroupOpen(from, item.group);
    const names = closed && item.cats.length > 0 ? `Categoriile: ${item.cats.map((c) => c.label).join(", ")}.` : null;
    setOpen(null);
    setRecent(item.key);
    setAsking({ item, to, q, names });
    ask({ key: item.key, choice: true });
  };

  const cancelAsk = (key: string) => {
    setAsking(null);
    ask({ key });
  };

  // focus follows the card into its new lane; after a drag the card flies from where it was let go
  useLayoutEffect(() => {
    if (!focusAsk) return;
    const li = boardRef.current?.querySelector<HTMLElement>(cardSel(focusAsk.key));
    const target = li?.querySelector<HTMLButtonElement>(focusAsk.choice ? ".ac-move-btn, .ac-ask-yes" : ".ac-card-main");
    if (!li || !target) return;
    const active = document.activeElement;
    if (focusAsk.ifLost && active && active !== document.body) return;
    target.focus();
    const from = focusAsk.fly;
    if (from && !reducedMotion() && typeof li.animate === "function") {
      const to = li.getBoundingClientRect();
      const ease = getComputedStyle(document.documentElement).getPropertyValue("--ease-out").trim() || "ease-out";
      li.style.animation = "none";
      li.animate([{ transform: `translate(${from.left - to.left}px, ${from.top - to.top}px)` }, { transform: "none" }], { duration: 320, easing: ease });
    }
  }, [focusAsk]);

  /* ---------- the "Mută la" choices ---------- */

  const toggle = (key: string) => {
    if (swallowClick.current) return;
    if (asking?.item.key === key) {
      cancelAsk(key);
      return;
    }
    setAsking(null);
    if (open === key) {
      setOpen(null);
      return;
    }
    setOpen(key);
    ask({ key, choice: true });
  };

  const close = (key: string) => {
    setOpen(null);
    ask({ key });
  };

  const onChoicesKey = (e: ReactKeyboardEvent<HTMLDivElement>, key: string, onEscape: (key: string) => void) => {
    if (e.key === "Escape") {
      e.preventDefault();
      e.stopPropagation();
      onEscape(key);
      return;
    }
    const items = Array.from(e.currentTarget.querySelectorAll<HTMLButtonElement>(".ac-move-btn, .ac-ask .btn"));
    if (!items.length) return;
    const i = items.findIndex((b) => b === document.activeElement);
    let next: number;
    if (e.key === "ArrowDown" || e.key === "ArrowRight") next = i < 0 ? 0 : (i + 1) % items.length;
    else if (e.key === "ArrowUp" || e.key === "ArrowLeft") next = i < 0 ? items.length - 1 : (i - 1 + items.length) % items.length;
    else if (e.key === "Home") next = 0;
    else if (e.key === "End") next = items.length - 1;
    else return;
    e.preventDefault();
    items[next]?.focus();
  };

  // a press anywhere outside the open card closes its choices (a question stays until it is answered)
  useEffect(() => {
    if (!open) return;
    const onDown = (e: PointerEvent) => {
      const li = boardRef.current?.querySelector(cardSel(open));
      if (li && e.target instanceof Node && li.contains(e.target)) return;
      setOpen(null);
    };
    document.addEventListener("pointerdown", onDown, true);
    return () => document.removeEventListener("pointerdown", onDown, true);
  }, [open]);

  /* ---------- dragging (mouse and pen) ---------- */

  const laneAt = (x: number, y: number): LaneId | null => {
    for (const el of boardRef.current?.querySelectorAll<HTMLElement>("[data-lane]") ?? []) {
      const r = el.getBoundingClientRect();
      if (x >= r.left && x <= r.right && y >= r.top && y <= r.bottom) return el.dataset.lane as LaneId;
    }
    return null;
  };

  const dropTarget = (hit: LaneId | null, from: LaneId): Mode | null => (hit && hit !== "mixed" && hit !== from ? hit : null);

  const placeGhost = () => {
    const p = press.current;
    const g = ghostRef.current;
    if (p && g) g.style.transform = `translate3d(${Math.round(pointer.current.x - p.offX)}px, ${Math.round(pointer.current.y - p.offY)}px, 0)`;
  };

  const onCardPointerDown = (e: ReactPointerEvent<HTMLButtonElement>, item: Item, from: LaneId) => {
    // a finger scrolls the page and taps open the choices; only a mouse or a pen drags
    if (e.pointerType === "touch" || e.button !== 0 || press.current) return;
    const box = (e.currentTarget.closest<HTMLElement>("[data-cat]") ?? e.currentTarget).getBoundingClientRect();
    press.current = { pointerId: e.pointerId, item, from, x0: e.clientX, y0: e.clientY, offX: e.clientX - box.left, offY: e.clientY - box.top, w: box.width, started: false };
    pointer.current = { x: e.clientX, y: e.clientY };
    let frame = 0;

    const paint = () => {
      frame = 0;
      const p = press.current;
      if (!p?.started) return;
      placeGhost();
      const next = dropTarget(laneAt(pointer.current.x, pointer.current.y), p.from);
      if (next !== overRef.current) {
        overRef.current = next;
        setOver(next);
      }
    };

    const onMovePtr = (ev: PointerEvent) => {
      const p = press.current;
      if (!p || ev.pointerId !== p.pointerId) return;
      pointer.current = { x: ev.clientX, y: ev.clientY };
      if (!p.started) {
        if (Math.hypot(ev.clientX - p.x0, ev.clientY - p.y0) < DRAG_START) return;
        p.started = true;
        setOpen(null);
        setAsking(null);
        setLifted({ item: p.item, from: p.from, w: p.w });
        document.documentElement.classList.add("ac-grabbing");
        window.getSelection()?.removeAllRanges();
      }
      if (!frame) frame = requestAnimationFrame(paint);
    };

    const onUp = (ev: PointerEvent) => {
      const p = press.current;
      if (!p || ev.pointerId !== p.pointerId) return;
      const to = p.started ? dropTarget(laneAt(ev.clientX, ev.clientY), p.from) : null;
      const at = p.started ? (ghostRef.current?.getBoundingClientRect() ?? null) : null;
      stop();
      if (to) tryMove(p.item, to, p.from, at);
    };

    const onCancel = (ev: PointerEvent) => {
      if (ev.pointerId === press.current?.pointerId) stop();
    };

    const onKey = (ev: KeyboardEvent) => {
      if (ev.key !== "Escape" || !press.current?.started) return;
      ev.preventDefault();
      ev.stopPropagation();
      const key = press.current.item.key;
      stop();
      ask({ key });
    };

    const noSelect = (ev: Event) => ev.preventDefault();
    const onBlur = () => stop();

    const stop = () => {
      const p = press.current;
      press.current = null;
      stopPress.current = null;
      if (frame) cancelAnimationFrame(frame);
      frame = 0;
      window.removeEventListener("pointermove", onMovePtr);
      window.removeEventListener("pointerup", onUp);
      window.removeEventListener("pointercancel", onCancel);
      window.removeEventListener("keydown", onKey, true);
      window.removeEventListener("selectstart", noSelect);
      window.removeEventListener("blur", onBlur);
      if (!p?.started) return;
      // the click that ends a drag is not a click on the card
      swallowClick.current = true;
      window.setTimeout(() => {
        swallowClick.current = false;
      }, 0);
      document.documentElement.classList.remove("ac-grabbing");
      overRef.current = null;
      setOver(null);
      setLifted(null);
    };

    window.addEventListener("pointermove", onMovePtr);
    window.addEventListener("pointerup", onUp);
    window.addEventListener("pointercancel", onCancel);
    window.addEventListener("keydown", onKey, true);
    window.addEventListener("selectstart", noSelect);
    window.addEventListener("blur", onBlur);
    stopPress.current = stop;
  };

  // the lifted copy appears where the card was taken
  useLayoutEffect(() => {
    if (lifted) placeGhost();
  }, [lifted]);

  // another song (or all songs) on the board: nothing stays open, asked or lifted; leaving the page ends a drag
  useEffect(() => {
    setOpen(null);
    setAsking(null);
    setExpanded({});
    stopPress.current?.();
  }, [scope]);
  useEffect(() => () => stopPress.current?.(), []);

  /* ---------- drawing ---------- */

  const dragging = lifted !== null;
  const laneClass = (id: LaneId) => {
    const c = ["ac-lane", `ac-lane--${id}`];
    if (lifted && id !== "mixed" && id !== lifted.from) c.push("is-target");
    if (over === id) c.push("is-over");
    if (expanded[id]) c.push("is-all");
    return c.join(" ");
  };

  const cardClass = (key: string, extra: string[] = []) => {
    const cls = ["ac-card", ...extra];
    if (open === key || asking?.item.key === key) cls.push("is-open");
    if (lifted?.item.key === key) cls.push("is-lifted");
    if (recent === key) cls.push("is-kept");
    return cls.join(" ");
  };

  /** The "Mută la" choices or the question, inside an open card. */
  const panels = (item: Item, laneId: LaneId) => {
    const panelId = `ac-move-${scope}-${item.key}`;
    const question = asking?.item.key === item.key ? asking : null;
    if (open === item.key && !question) {
      return (
        <div
          id={panelId}
          className="ac-move"
          role="group"
          aria-label={item.group ? `Mută ${whatOf(item)}` : `Mută ${item.label} la`}
          onKeyDown={(e) => onChoicesKey(e, item.key, close)}
        >
          <div className="ac-move-head">
            <span className="ac-move-title">{item.group ? item.group.label : "Mută la"}</span>
            <button type="button" className="ac-x" aria-label="Închide" onClick={() => close(item.key)}>
              ×
            </button>
          </div>
          {MODES.filter((m) => m.id !== laneId).map((m) => (
            <button key={m.id} type="button" className="ac-move-btn" onClick={() => tryMove(item, m.id, laneId, null)}>
              <Mark mode={m.id} /> {item.group ? `Mută ${whatOf(item)} în ${m.label}` : m.label}
            </button>
          ))}
        </div>
      );
    }
    if (!question) return null;
    return (
      <div
        id={panelId}
        className="ac-ask"
        role="group"
        aria-label={question.q.title}
        aria-describedby={[question.q.text ? `${panelId}-text` : null, question.names ? `${panelId}-names` : null].filter(Boolean).join(" ") || undefined}
        onKeyDown={(e) => onChoicesKey(e, item.key, cancelAsk)}
      >
        <p className="ac-ask-title">{question.q.title}</p>
        {question.q.text && (
          <p id={`${panelId}-text`} className="ac-ask-text">
            {question.q.text}
          </p>
        )}
        {question.names && (
          <p id={`${panelId}-names`} className="ac-ask-text">
            {question.names}
          </p>
        )}
        <div className="ac-ask-btns">
          <button type="button" className="btn btn-primary ac-ask-yes" onClick={() => void move(item, question.to, null)}>
            {question.q.yes}
          </button>
          <button type="button" className="btn btn-secondary" onClick={() => cancelAsk(item.key)}>
            Renunță
          </button>
        </div>
      </div>
    );
  };

  /** One category: the whole card is its handle (drag, or press for "Mută la"). */
  const card = (c: Category, laneId: LaneId, laneLabel: string, row = false) => {
    const item = catItem(c);
    const split = laneId === "mixed" ? (splitOf?.(c.id) ?? null) : null;
    const isOpen = open === c.id || asking?.item.key === c.id;
    const panelId = `ac-move-${scope}-${c.id}`;
    return (
      <li key={c.id} data-cat={c.id} className={cardClass(c.id, row ? ["ac-card--row"] : [])}>
        <button
          type="button"
          className="ac-card-main"
          aria-label={`${c.label}, ${laneLabel}${split ? ` (${split})` : ""}. Mută`}
          aria-expanded={isOpen}
          aria-controls={isOpen ? panelId : undefined}
          onPointerDown={(e) => onCardPointerDown(e, item, laneId)}
          onClick={() => toggle(c.id)}
          onKeyDown={(e) => {
            if (e.key !== "Escape") return;
            if (asking?.item.key === c.id) {
              e.preventDefault();
              cancelAsk(c.id);
            } else if (open === c.id) {
              e.preventDefault();
              setOpen(null);
            }
          }}
        >
          <span className="ac-grip" aria-hidden="true" />
          <span className="ac-card-text">
            <span className="ac-card-label">{c.label}</span>
            {split && <span className="ac-card-sub">{split}</span>}
          </span>
        </button>
        {panels(item, laneId)}
      </li>
    );
  };

  /** One group in one lane: a handle that moves the whole group, and a button that opens its categories here. */
  const groupCard = (slot: Extract<Slot, { kind: "group" }>, laneId: LaneId, laneLabel: string) => {
    const g = slot.group;
    const key = groupKey(g.id, laneId);
    const item: Item = { key, label: g.label, cats: slot.cats, group: g };
    const n = slot.cats.length;
    const count = n === slot.total ? `${n}` : `${n} din ${slot.total}`;
    const countWords = n === slot.total ? `${n} ${n === 1 ? "categorie" : "categorii"}` : `${n} din ${slot.total} categorii`;
    const shown = isGroupOpen(laneId, g);
    const moving = open === key || asking?.item.key === key;
    const rowsId = `ac-rows-${scope}-${key}`;
    const descId = `${rowsId}-d`;
    return (
      <Fragment key={key}>
      <li data-cat={key} className={cardClass(key, ["ac-gcard"])}>
        <div className="ac-gcard-row">
          <button
            type="button"
            className="ac-gcard-handle"
            aria-label={`Mută ${whatOf(item)}`}
            aria-expanded={moving}
            aria-controls={moving ? `ac-move-${scope}-${key}` : undefined}
            onPointerDown={(e) => onCardPointerDown(e, item, laneId)}
            onClick={() => toggle(key)}
            onKeyDown={(e) => {
              if (e.key !== "Escape") return;
              if (asking?.item.key === key) {
                e.preventDefault();
                cancelAsk(key);
              } else if (open === key) {
                e.preventDefault();
                setOpen(null);
              }
            }}
          >
            <span className="ac-grip" aria-hidden="true" />
          </button>
          <button
            type="button"
            className="ac-card-main ac-gcard-main"
            aria-label={`${g.label}: ${countWords} pe ${laneLabel}`}
            aria-expanded={shown}
            aria-controls={shown ? rowsId : undefined}
            aria-describedby={shown && g.description ? descId : undefined}
            onPointerDown={(e) => onCardPointerDown(e, item, laneId)}
            onClick={() => {
              if (!swallowClick.current) setGroupOpen(laneId, g.id, !shown);
            }}
          >
            <span className="ac-card-text">
              <span className="ac-card-label">{g.label}</span>
            </span>
            <span className="ac-gcard-count">{count}</span>
            <span className="ac-chevron" aria-hidden="true" />
          </button>
        </div>
        {panels(item, laneId)}
      </li>
      {shown && (
        <li className="ac-gcard-rows">
          {g.description && (
            <p className="ac-gcard-desc" id={descId}>
              {g.description}
            </p>
          )}
          <ul id={rowsId} className="ac-gcard-list" aria-label={g.label}>
            {slot.cats.map((c) => card(c, laneId, laneLabel, true))}
          </ul>
        </li>
      )}
      </Fragment>
    );
  };

  const laneBody = (laneCats: Category[], laneId: LaneId, laneLabel: string) =>
    slotsOf(laneCats).map((slot) => (slot.kind === "group" ? groupCard(slot, laneId, laneLabel) : card(slot.cat, laneId, laneLabel)));

  const more = (id: LaneId, n: number) =>
    !grouped &&
    n > LANE_PREVIEW && (
      <button
        type="button"
        className="ac-lane-more"
        aria-expanded={expanded[id] === true}
        onClick={() => setExpanded((x) => ({ ...x, [id]: !x[id] }))}
      >
        {expanded[id] ? `Arată doar primele ${LANE_PREVIEW}` : `Arată toate cele ${n}`}
      </button>
    );

  const catsWord = (n: number) => `${n} ${plural(n, "categorie", "categorii", "de categorii")}`;

  const ghostLabel = lifted ? (lifted.item.group ? `${lifted.item.label} · ${lifted.item.cats.length}` : lifted.item.label) : "";

  return (
    <div className="ac-board">
      {grouped ? (
        <p className="ac-muted ac-board-hint">
          Apasă pe un grup ca să-l deschizi și pe o categorie ca s-o muți. Punctele din stânga unui grup mută tot grupul.
        </p>
      ) : (
        <p className="ac-muted ac-board-hint">
          <span className="ac-hint-fine">Apasă pe un card ca să-l muți, sau trage-l cu mouse-ul în altă coloană.</span>
          <span className="ac-hint-touch">Apasă pe un card ca să-l muți.</span>
        </p>
      )}
      <div
        ref={boardRef}
        className={`ac-lanes${grouped ? " ac-lanes--grouped" : ""}${dragging ? " is-dragging" : ""}`}
        role="group"
        aria-label={`Categoriile pentru ${label}`}
      >
        {lanes.map((lane) => (
          <div key={lane.id} data-lane={lane.id} className={laneClass(lane.id)}>
            <h3 className="ac-h3 ac-lane-head" id={`ac-lane-${scope}-${lane.id}`}>
              <Mark mode={lane.id} /> {lane.label} <span className="ac-count">{catsWord(lane.cats.length)}</span>
            </h3>
            <p className="ac-lane-note" id={`ac-lane-${scope}-${lane.id}-note`}>
              {LANE_LINE[lane.id]}
            </p>
            <ul className="ac-lane-list" aria-labelledby={`ac-lane-${scope}-${lane.id}`} aria-describedby={`ac-lane-${scope}-${lane.id}-note`}>
              {laneBody(lane.cats, lane.id, lane.label)}
              {lane.cats.length === 0 && <li className="ac-empty ac-lane-empty">Nicio categorie.</li>}
            </ul>
            {more(lane.id, lane.cats.length)}
            {over === lane.id && (
              <span className="ac-lane-drop" aria-hidden="true">
                Lasă aici
              </span>
            )}
          </div>
        ))}
        {mixed.length > 0 && (
          <div data-lane="mixed" className={laneClass("mixed")}>
            <h3 className="ac-h3 ac-lane-head" id={`ac-lane-${scope}-mixed`}>
              <Mark mode="mixed" /> Diferă pe piese <span className="ac-count">{catsWord(mixed.length)}</span>
            </h3>
            <p className="ac-lane-note">Categorii unde piesele tale au reguli diferite. Mutarea de aici le aduce pe toate la aceeași regulă.</p>
            <ul className="ac-lane-list" aria-labelledby={`ac-lane-${scope}-mixed`}>
              {laneBody(mixed, "mixed", "Diferă pe piese")}
            </ul>
            {more("mixed", mixed.length)}
          </div>
        )}
      </div>
      {lifted &&
        createPortal(
          <div ref={ghostRef} className="ac-ghost" style={{ width: lifted.w }} aria-hidden="true">
            <span className="ac-ghost-card">
              <span className="ac-grip" />
              <span className="ac-card-label">{ghostLabel}</span>
            </span>
          </div>,
          document.body,
        )}
    </div>
  );
}
