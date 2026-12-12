// The rules of one song (or of all of one artist's songs) as a kanban board: one lane per mode, one card per
// category. A card moves by dragging it with a mouse or pen to another lane (Pointer Events and lane rectangles, no
// HTML5 drag and drop, no library) or, since dragging must never be the only way (WCAG 2.5.7), by a click, a tap or
// Enter that opens the "Mută la" choices (arrow keys pick, Escape closes). A finger never starts a drag, so the
// page still scrolls under it. Moves are optimistic: the card sits in its new lane at once and goes back if the
// save fails (the page's message line says why). A board for many songs asks first, inside the card, naming how
// many songs change ("confirmMove"). "Diferă pe piese" holds categories that differ from song to song; it sits
// under the three lanes (the board never jumps from three to four columns), each card says how the songs divide,
// and it is not a drop target. On a phone a lane shows its first six cards and "Arată toate". Styles in
// artist.css (ac-lanes, ac-lane, ac-card, ac-move, ac-ask, ac-ghost).

import { useEffect, useLayoutEffect, useRef, useState } from "react";
import type { KeyboardEvent as ReactKeyboardEvent, PointerEvent as ReactPointerEvent } from "react";
import { createPortal } from "react-dom";
import { MODES } from "../artistData";
import type { Category, Mode } from "../artistData";
import { Mark } from "./parts";

type LaneId = Mode | "mixed";

/** How far (px) a pressed card must travel before it lifts: a shorter press is a click. */
const DRAG_START = 6;
/** On a phone a lane shows this many cards until "Arată toate" (CSS hides the rest at 900px and below). */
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
  /** Saves the move. Resolves false when the save failed; the page has already said why. */
  onMove: (cat: string, mode: Mode) => Promise<boolean>;
  /** A question to answer before the move, or null to move at once. */
  confirmMove?: (cat: Category, to: Mode, from: LaneId) => MoveQuestion | null;
  /** Under a card in "Diferă pe piese": how the songs divide ("10 pe Doar cu acord, 2 pe Automat"). */
  splitOf?: (cat: string) => string | null;
  /** True while a drag, an open "Mută la" or a question is on the board: the page then waits to re-read the rules. */
  onHold?: (held: boolean) => void;
}

interface Press {
  pointerId: number;
  cat: Category;
  from: LaneId;
  x0: number;
  y0: number;
  offX: number;
  offY: number;
  w: number;
  started: boolean;
}

interface Lifted {
  cat: Category;
  from: LaneId;
  w: number;
}

interface Asking {
  cat: Category;
  to: Mode;
  q: MoveQuestion;
}

interface FocusAsk {
  cat: string;
  n: number;
  /** only when the focus fell to the page (the card it was on went back to its lane) */
  ifLost?: boolean;
  /** where the lifted copy was let go: the card flies from there to its place */
  fly?: DOMRect | null;
  /** the first "Mută la" choice (or the question's first button) instead of the card */
  choice?: boolean;
}

const reducedMotion = () => window.matchMedia?.("(prefers-reduced-motion: reduce)").matches ?? false;
const cardSel = (cat: string) => `[data-cat="${CSS.escape(cat)}"]`;

export function Board({ scope, label, cats, modeOf, onMove, confirmMove, splitOf, onHold }: Props) {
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

  const keyOf = (cat: string) => `${scope}\u0000${cat}`;
  const modeNow = (cat: string): LaneId => saving[keyOf(cat)]?.mode ?? modeOf(cat);
  const ask = (a: Omit<FocusAsk, "n">) => setFocusAsk({ ...a, n: ++seq.current });

  const lanes: { id: Mode; label: string; cats: Category[] }[] = MODES.map((m) => ({ id: m.id, label: m.label, cats: cats.filter((c) => modeNow(c.id) === m.id) }));
  const mixed = cats.filter((c) => modeNow(c.id) === "mixed");

  // the page waits to re-read the rules while something is open or lifted here
  const held = open !== null || asking !== null || lifted !== null;
  useEffect(() => {
    onHold?.(held);
  }, [held, onHold]);
  useEffect(() => () => onHold?.(false), [onHold]);

  /* ---------- moving ---------- */

  const move = async (cat: Category, to: Mode, fly: DOMRect | null) => {
    const key = keyOf(cat.id);
    const n = ++seq.current;
    setSaving((s) => ({ ...s, [key]: { mode: to, n } }));
    setOpen(null);
    setAsking(null);
    setRecent(cat.id);
    ask({ cat: cat.id, fly });
    const ok = await onMove(cat.id, to);
    // the rules are read again by now: the card stays (saved) or goes back (refused); a later move of the same card wins
    setSaving((s) => {
      if (s[key]?.n !== n) return s;
      const rest = { ...s };
      delete rest[key];
      return rest;
    });
    if (!ok) ask({ cat: cat.id, ifLost: true });
  };

  /** A move from a click, a key or a drop: asks first when the page wants it to. */
  const tryMove = (cat: Category, to: Mode, from: LaneId, fly: DOMRect | null) => {
    const q = confirmMove?.(cat, to, from) ?? null;
    if (!q) {
      void move(cat, to, fly);
      return;
    }
    setOpen(null);
    setRecent(cat.id);
    setAsking({ cat, to, q });
    ask({ cat: cat.id, choice: true });
  };

  const cancelAsk = (cat: string) => {
    setAsking(null);
    ask({ cat });
  };

  // focus follows the card into its new lane; after a drag the card flies from where it was let go
  useLayoutEffect(() => {
    if (!focusAsk) return;
    const li = boardRef.current?.querySelector<HTMLElement>(cardSel(focusAsk.cat));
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

  const toggle = (cat: string) => {
    if (swallowClick.current) return;
    if (asking?.cat.id === cat) {
      cancelAsk(cat);
      return;
    }
    setAsking(null);
    if (open === cat) {
      setOpen(null);
      return;
    }
    setOpen(cat);
    ask({ cat, choice: true });
  };

  const close = (cat: string) => {
    setOpen(null);
    ask({ cat });
  };

  const onChoicesKey = (e: ReactKeyboardEvent<HTMLDivElement>, cat: string, onEscape: (cat: string) => void) => {
    if (e.key === "Escape") {
      e.preventDefault();
      e.stopPropagation();
      onEscape(cat);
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

  const onCardPointerDown = (e: ReactPointerEvent<HTMLButtonElement>, cat: Category, from: LaneId) => {
    // a finger scrolls the page and taps open the choices; only a mouse or a pen drags
    if (e.pointerType === "touch" || e.button !== 0 || press.current) return;
    const box = (e.currentTarget.closest<HTMLElement>("[data-cat]") ?? e.currentTarget).getBoundingClientRect();
    press.current = { pointerId: e.pointerId, cat, from, x0: e.clientX, y0: e.clientY, offX: e.clientX - box.left, offY: e.clientY - box.top, w: box.width, started: false };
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
        setLifted({ cat: p.cat, from: p.from, w: p.w });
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
      if (to) tryMove(p.cat, to, p.from, at);
    };

    const onCancel = (ev: PointerEvent) => {
      if (ev.pointerId === press.current?.pointerId) stop();
    };

    const onKey = (ev: KeyboardEvent) => {
      if (ev.key !== "Escape" || !press.current?.started) return;
      ev.preventDefault();
      ev.stopPropagation();
      const cat = press.current.cat.id;
      stop();
      ask({ cat });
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

  const card = (c: Category, laneId: LaneId, laneLabel: string) => {
    const isOpen = open === c.id;
    const question = asking?.cat.id === c.id ? asking : null;
    const split = laneId === "mixed" ? (splitOf?.(c.id) ?? null) : null;
    const cls = ["ac-card"];
    if (isOpen || question) cls.push("is-open");
    if (lifted?.cat.id === c.id) cls.push("is-lifted");
    if (recent === c.id) cls.push("is-kept");
    const panelId = `ac-move-${scope}-${c.id}`;
    return (
      <li key={c.id} data-cat={c.id} className={cls.join(" ")}>
        <button
          type="button"
          className="ac-card-main"
          aria-label={`${c.label}, ${laneLabel}${split ? ` (${split})` : ""}. Mută`}
          aria-expanded={isOpen || question !== null}
          aria-controls={isOpen || question ? panelId : undefined}
          onPointerDown={(e) => onCardPointerDown(e, c, laneId)}
          onClick={() => toggle(c.id)}
          onKeyDown={(e) => {
            if (e.key !== "Escape") return;
            if (question) {
              e.preventDefault();
              cancelAsk(c.id);
            } else if (isOpen) {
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
        {isOpen && !question && (
          <div id={panelId} className="ac-move" role="group" aria-label={`Mută ${c.label} la`} onKeyDown={(e) => onChoicesKey(e, c.id, close)}>
            <div className="ac-move-head">
              <span className="ac-move-title">Mută la</span>
              <button type="button" className="ac-x" aria-label="Închide" onClick={() => close(c.id)}>
                ×
              </button>
            </div>
            {MODES.filter((m) => m.id !== laneId).map((m) => (
              <button key={m.id} type="button" className="ac-move-btn" onClick={() => tryMove(c, m.id, laneId, null)}>
                <Mark mode={m.id} /> {m.label}
              </button>
            ))}
          </div>
        )}
        {question && (
          <div
            id={panelId}
            className="ac-ask"
            role="group"
            aria-label={question.q.title}
            aria-describedby={question.q.text ? `${panelId}-text` : undefined}
            onKeyDown={(e) => onChoicesKey(e, c.id, cancelAsk)}
          >
            <p className="ac-ask-title">{question.q.title}</p>
            {question.q.text && (
              <p id={`${panelId}-text`} className="ac-ask-text">
                {question.q.text}
              </p>
            )}
            <div className="ac-ask-btns">
              <button type="button" className="btn btn-primary ac-ask-yes" onClick={() => void move(c, question.to, null)}>
                {question.q.yes}
              </button>
              <button type="button" className="btn btn-secondary" onClick={() => cancelAsk(c.id)}>
                Renunță
              </button>
            </div>
          </div>
        )}
      </li>
    );
  };

  const more = (id: LaneId, n: number) =>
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

  return (
    <div className="ac-board">
      <div ref={boardRef} className={`ac-lanes${dragging ? " is-dragging" : ""}`} role="group" aria-label={`Categoriile pentru ${label}`}>
        {lanes.map((lane) => (
          <div key={lane.id} data-lane={lane.id} className={laneClass(lane.id)}>
            <h3 className="ac-h3 ac-lane-head" id={`ac-lane-${scope}-${lane.id}`}>
              <Mark mode={lane.id} /> {lane.label} <span className="ac-count">{lane.cats.length}</span>
            </h3>
            <ul className="ac-lane-list" aria-labelledby={`ac-lane-${scope}-${lane.id}`}>
              {lane.cats.map((c) => card(c, lane.id, lane.label))}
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
              <Mark mode="mixed" /> Diferă pe piese <span className="ac-count">{mixed.length}</span>
            </h3>
            <p className="ac-lane-note">Categorii unde piesele tale au reguli diferite. Mutarea de aici le aduce pe toate la aceeași regulă.</p>
            <ul className="ac-lane-list" aria-labelledby={`ac-lane-${scope}-mixed`}>
              {mixed.map((c) => card(c, "mixed", "Diferă pe piese"))}
            </ul>
            {more("mixed", mixed.length)}
          </div>
        )}
      </div>
      <p className="ac-muted ac-board-hint">
        <span className="ac-hint-fine">Apasă pe un card ca să-l muți, sau trage-l cu mouse-ul în altă coloană.</span>
        <span className="ac-hint-touch">Apasă pe un card ca să-l muți.</span>
      </p>
      {lifted &&
        createPortal(
          <div ref={ghostRef} className="ac-ghost" style={{ width: lifted.w }} aria-hidden="true">
            <span className="ac-ghost-card">
              <span className="ac-grip" />
              <span className="ac-card-label">{lifted.cat.label}</span>
            </span>
          </div>,
          document.body,
        )}
    </div>
  );
}
