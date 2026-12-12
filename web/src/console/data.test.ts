import { describe, expect, it } from "vitest";
import {
  catalogueArtists,
  countKinds,
  creditsInclude,
  deriveSummary,
  eventsFromSale,
  mergeSummary,
  readAdScreen,
  readCatalogue,
  readClearanceAnswer,
  readEvents,
  readLeadBrief,
  readSaleDetail,
  readSales,
  readSummary,
} from "./data";
import { categoryLabel, fmtDay, fmtMoney, fmtTime, fmtWhen, lowerFirst, monthsLabel, videosLabel, personDecisionText, plural, refusalText, rightsLabel, secondsLabel, statusText, waitedLabel } from "./words";

const now = new Date().toISOString();

const sale = {
  sale_id: "s_001",
  licence_id: "SN-2026-0001",
  created_at: now,
  customer_kind: "festival_sponsor",
  customer_name: "Cafea Exemplu",
  category: "coffee",
  song_id: "demo-01",
  use: { platforms: ["tiktok", "instagram"], paid: false, territory: "RO", videos: 1, months: 12 },
  price: { amount: 149, currency: "EUR", example: true },
  split: { master: 0.5, composition: 0.3, artist: 0.2 },
  status: "draft_issued",
  refusal_reason: null,
};

describe("console data readers", () => {
  it("reads the contract shape, bare or wrapped", () => {
    const a = readSales([sale]);
    const b = readSales({ sales: [sale] });
    expect(a).toEqual(b);
    expect(a[0]?.price).toEqual({ amount: 149, currency: "EUR" });
    expect(a[0]?.split?.artist).toBe(0.2);
  });

  it("keeps only the split parts that are there, above zero, and the engine's note", () => {
    const [two] = readSales([{ ...sale, split: { master: 0.5, composition: 0.5 }, split_note: "Împărțire exemplu." }]);
    expect(two?.split).toEqual({ master: 0.5, composition: 0.5 });
    expect(two?.split_note).toBe("Împărțire exemplu.");
    const [zero] = readSales([{ ...sale, split: { master: 1, composition: 0, artist: null } }]);
    expect(zero?.split).toEqual({ master: 1 });
    const [old] = readSales([sale]);
    expect(old?.split).toEqual({ master: 0.5, composition: 0.3, artist: 0.2 });
    expect(old?.split_note).toBeNull();
    expect(readSales([{ ...sale, split: { master: 0 } }])[0]?.split).toBeNull();
  });

  it("survives missing and wrong fields", () => {
    const [s] = readSales([{ sale_id: 7, price: "x", split: { master: "x" } }]);
    expect(s?.sale_id).toBe("7");
    expect(s?.price).toBeNull();
    expect(s?.split).toBeNull();
    expect(readSales(null)).toEqual([]);
    expect(readSummary("nope").issuedToday).toBeNull();
    expect(readCatalogue({ songs: [{ rights: "clear" }] })).toEqual([]);
  });

  it("sorts newest first", () => {
    const old = { ...sale, sale_id: "s_000", created_at: "2026-01-01T00:00:00Z" };
    expect(readSales([old, sale]).map((s) => s.sale_id)).toEqual(["s_001", "s_000"]);
  });

  it("reads summary variants and fills gaps from the sales list", () => {
    const api = readSummary({ issued_today: 3, example_total: { amount: 400, currency: "EUR" }, by_customer_kind: { agency: 2 } });
    expect(api.issuedToday).toBe(3);
    expect(api.byKind).toEqual({ agency: 2 });
    const refused = { ...sale, sale_id: "s_002", status: "refused", refusal_reason: "artistul nu acceptă pariuri", price: null, split: null };
    const derived = deriveSummary(readSales([sale, refused]));
    expect(derived.refused).toBe(1);
    expect(derived.requestsToday).toBe(2);
    const m = mergeSummary(api, derived);
    expect(m?.issuedToday).toBe(3);
    expect(m?.refused).toBe(1);
    expect(m?.bySong?.["demo-01"]).toEqual({ issued: 1, refused: 1, total: 2 });
  });

  it("reads the catalogue file shape", () => {
    const c = readCatalogue({ songs: [{ song_id: "demo-01", rights: "clear", tier: "hit", rules: { refused_categories: ["betting"], artist_share: 0.2 } }] });
    expect(c[0]).toMatchObject({ song_id: "demo-01", title: null, tempo_bpm: null, refused_categories: ["betting"], artist_share: 0.2 });
  });

  it("reads the lifecycle fields of a sale", () => {
    const [s] = readSales([
      { ...sale, status: "lead", lead_reasons: ["Promovare plătită la nivel global", 3, null], seed: true, video_path: "renders/r_001.mp4",
        decision: { by: "rules", rule: "handoff", at: now }, seconds_to_draft: "47" },
    ]);
    expect(s?.lead_reasons).toEqual(["Promovare plătită la nivel global", "3"]);
    expect(s?.seed).toBe(true);
    expect(s?.video_path).toBe("renders/r_001.mp4");
    expect(s?.decision).toEqual({ by: "rules", by_label: null, rule: "handoff", at: now, customer_line: null });
    expect(s?.seconds_to_draft).toBe(47);
    const [old] = readSales([sale]);
    expect(old?.lead_reasons).toEqual([]);
    expect(old?.pending_reason).toBeNull();
    expect(old?.decision).toBeNull();
    expect(old?.rule_now).toBeNull();
    expect(old?.identity).toBeNull();
    expect(old?.brand_note).toBeNull();
  });

  it("reads who decided, the rule as it is now and the brand fields", () => {
    const [s] = readSales([
      { ...sale, status: "pending_approval", licence_id: null, rule_now: "refused", identity: "account",
        decision: { by: "artist", by_label: "Artistul", rule: "approval", at: now } },
    ]);
    expect(s?.rule_now).toBe("refused");
    expect(s?.identity).toBe("account");
    expect(s?.decision?.by).toBe("artist");
    expect(s?.decision?.by_label).toBe("Artistul");
    const [b] = readSales([{ ...sale, brand_note: "Brandul e validat.", decision: { by: "rules", rule: "brand_approved", customer_line: "Brand validat." } }]);
    expect(b?.brand_note).toBe("Brandul e validat.");
    expect(b?.decision?.customer_line).toBe("Brand validat.");
  });

  it("orders the trail oldest first and keeps the order within a second", () => {
    const ev = readEvents([
      { at: "2026-12-12T12:57:05Z", kind: "draft_issued", label: "Draft emis", by: "label" },
      { at: "2026-12-12T12:57:04Z", kind: "requested", label: "Cerere primită", by: "brand", detail: { text: "Cafea Exemplu cere piesa." } },
      { at: "2026-12-12T12:57:04Z", kind: "rule_applied", by: "rules" },
      { at: "2026-12-12T12:57:04Z", kind: null },
    ]);
    expect(ev.map((e) => e.kind)).toEqual(["requested", "rule_applied", "draft_issued"]);
    expect(ev[0]?.text).toBe("Cafea Exemplu cere piesa.");
    const d = readSaleDetail({ ...sale, events: ev.length ? [{ at: now, kind: "requested" }] : [] });
    expect(d.sale?.sale_id).toBe("s_001");
    expect(d.events).toHaveLength(1);
    expect(readSaleDetail(null)).toEqual({ sale: null, events: [] });
  });

  it("builds a short trail from the row when the server sends none", () => {
    const [s] = readSales([
      { ...sale, decision: { by: "label", rule: "approval", at: "2026-12-12T13:00:00Z" }, issued_at: "2026-12-12T13:00:00Z",
        created_at: "2026-12-12T12:58:00Z" },
    ]);
    expect(s && eventsFromSale(s).map((e) => e.kind)).toEqual(["requested", "waiting", "approved", "draft_issued"]);
  });

  it("follows decision.by in the row's own trail: the artist decided, not the label", () => {
    const [s] = readSales([
      { ...sale, decision: { by: "artist", rule: "approval", at: "2026-12-12T13:00:00Z" }, issued_at: "2026-12-12T13:00:00Z" },
    ]);
    const steps = s ? eventsFromSale(s) : [];
    expect(steps.find((e) => e.kind === "approved")?.by).toBe("artist");
    expect(steps.find((e) => e.kind === "draft_issued")?.by).toBe("artist");
    const [r] = readSales([{ ...sale, licence_id: null, status: "refused", refusal_reason: "Refuzat: fără pariuri", decision: null }]);
    expect(r && eventsFromSale(r).map((e) => [e.kind, e.by])).toEqual([["requested", "brand"], ["refused", "rules"]]);
  });

  it("reads the model's campaign summary and ad description, missing fields and all", () => {
    const b = readLeadBrief({ brief: { summary: "Rezumat.", points: ["a", 2], questions: null }, note: "Nimic nu a fost trimis.", written_by: "claude" });
    expect(b).toEqual({ summary: "Rezumat.", points: ["a", "2"], questions: [], note: "Nimic nu a fost trimis.", writtenBy: "claude" });
    expect(readLeadBrief(null)).toEqual({ summary: null, points: [], questions: [], note: null, writtenBy: null });
    const sc = readAdScreen({ summary: "O ruletă.", seen_categories: ["betting", { id: "alcohol", label: "Alcool" }, 3], warning: "Verifică.", checked: true });
    expect(sc.seen).toEqual([{ id: "betting", label: null }, { id: "alcohol", label: "Alcool" }]);
    expect(sc.warning).toBe("Verifică.");
    expect(readAdScreen({ checked: false, note: "Fără cadre." })).toMatchObject({ checked: false, note: "Fără cadre.", seen: [] });
  });

  it("reads a draft's platform steps, and nothing when the server sends none", () => {
    const clearance = {
      window: { from: "2026-12-12", to: "2027-12-12" },
      items: [
        { platform: "tiktok", platform_label: "TikTok", account: "@exemplu.demo", kind: "allowlist", status: "done", status_label: "Făcut", done_at: now, source: "Ghid TikTok" },
        { platform: "instagram", kind: "proof", account: null, status: "missing_account" },
        { platform: null, title: "fără platformă" },
      ],
      note: "Nimic nu a fost trimis.",
    };
    const [s] = readSales([{ ...sale, clearance }]);
    expect(s?.clearance?.from).toBe("2026-12-12");
    expect(s?.clearance?.items.map((i) => i.platform)).toEqual(["tiktok", "instagram"]);
    expect(s?.clearance?.items[0]?.statusLabel).toBe("Făcut");
    expect(s?.clearance?.items[1]?.platformLabel).toBe("instagram");
    expect(s?.clearance?.items[1]?.account).toBeNull();
    expect(s?.clearance?.note).toBe("Nimic nu a fost trimis.");
    expect(readSales([sale])[0]?.clearance).toBeNull();
    expect(readSales([{ ...sale, clearance: null }])[0]?.clearance).toBeNull();
    const [open] = readSales([{ ...sale, clearance: { window: null, items: [] } }]);
    expect(open?.clearance).toEqual({ from: null, to: null, items: [], note: null });
    expect(readClearanceAnswer({ ...sale, clearance })?.items).toHaveLength(2);
    expect(readClearanceAnswer(clearance)?.items).toHaveLength(2);
    expect(readClearanceAnswer({ ok: true })).toBeNull();
  });

  it("counts customer kinds over every row given, any date", () => {
    const old = { ...sale, sale_id: "s_000", created_at: "2025-01-01T00:00:00Z", customer_kind: "agency" };
    expect(countKinds(readSales([sale, old]))).toEqual({ local_brand: 0, festival_sponsor: 1, creator_brand_deal: 0, agency: 1 });
  });

  it("lists each artist once and matches credits", () => {
    const songs = readCatalogue({
      songs: [
        { song_id: "a", artist: "INNA" },
        { song_id: "b", artist: "Morandi feat. INNA" },
        { song_id: "c", artist: "Inna" },
        { song_id: "d", artist: "Carla's Dreams x INNA x Irina Rimes" },
        { song_id: "e", artist: "" },
      ],
    });
    expect(catalogueArtists(songs)).toEqual(["Carla's Dreams", "INNA", "Irina Rimes", "Morandi"]);
    expect(creditsInclude("Vanotek feat. Eneli", "eneli")).toBe(true);
    expect(creditsInclude("Vanotek", "Eneli")).toBe(false);
    expect(creditsInclude(null, null)).toBe(true);
    expect(creditsInclude(null, "INNA")).toBe(false);
  });
});

describe("console words", () => {
  it("uses Romanian plurals", () => {
    expect(plural(1, "cerere", "cereri", "de cereri")).toBe("cerere");
    expect(plural(0, "cerere", "cereri", "de cereri")).toBe("cereri");
    expect(plural(5, "cerere", "cereri", "de cereri")).toBe("cereri");
    expect(plural(20, "cerere", "cereri", "de cereri")).toBe("de cereri");
    expect(plural(101, "cerere", "cereri", "de cereri")).toBe("cereri");
  });
  it("names the rule in a refusal once, in the feminine (cererea)", () => {
    expect(refusalText("artistul nu acceptă pariuri")).toBe("Refuzată: artistul nu acceptă pariuri");
    expect(refusalText("Refuzat: artistul nu acceptă pariuri")).toBe("Refuzată: artistul nu acceptă pariuri");
    expect(refusalText("Refuzată de casa de discuri")).toBe("Refuzată de casa de discuri");
    expect(refusalText("Refuzat de artist la aprobare")).toBe("Refuzată de artist la aprobare");
  });
  it("uses one term per status and per rights state", () => {
    expect(statusText("refused")).toBe("Refuzată");
    expect(statusText("revoked")).toBe("Draft retras");
    expect(statusText("lead")).toBe("Pregătită pentru echipa de parteneriate");
    expect(rightsLabel("clear")).toBe("verificate");
    expect(rightsLabel("excluded")).toBe("scoasă din catalog");
  });
  it("says who decided only for a person", () => {
    expect(personDecisionText("artist", "draft_issued")).toBe("Aprobată de artist");
    expect(personDecisionText("label", "refused")).toBe("Refuzată de casa de discuri");
    expect(personDecisionText("rules", "refused")).toBeNull();
    expect(lowerFirst("Casa de discuri")).toBe("casa de discuri");
    expect(lowerFirst("INNA")).toBe("INNA");
  });
  it("writes one time format: the hour today, the date another day", () => {
    const today = new Date(2026, 11, 12, 10, 0, 0);
    const sameDay = new Date(2026, 11, 12, 9, 5, 7).toISOString();
    expect(fmtWhen(sameDay, today)).toBe(fmtTime(sameDay));
    expect(fmtWhen(new Date(2026, 11, 11, 15, 22, 3).toISOString(), today)).toBe("11 dec, 15:22");
    expect(fmtWhen(new Date(2025, 11, 11, 15, 22, 3).toISOString(), today)).toBe("11 dec 2025, 15:22");
    expect(fmtWhen(null, today)).toBe("—");
  });
  it("writes a calendar day with its year", () => {
    expect(fmtDay("2026-12-12")).toBe("12 dec. 2026");
    expect(fmtDay("2027-05-03")).toBe("3 mai 2027");
    expect(fmtDay(new Date(2027, 0, 9, 12).toISOString())).toBe("9 ian. 2027");
    expect(fmtDay(null)).toBeNull();
    expect(fmtDay("x")).toBeNull();
  });

  it("says how long a request has waited", () => {
    const t = new Date(2026, 11, 12, 10, 0, 0);
    const at = t.toISOString();
    expect(waitedLabel(at, t.getTime() + 30_000)).toBe("Așteaptă de mai puțin de un minut");
    expect(waitedLabel(at, t.getTime() + 12 * 60_000)).toBe("Așteaptă de 12\u00a0min");
    expect(waitedLabel(at, t.getTime() + 125 * 60_000)).toBe("Așteaptă de 2\u00a0h 05\u00a0min");
    expect(waitedLabel(at, t.getTime() + 3 * 86_400_000)).toBe("Așteaptă de 3\u00a0zile");
    expect(waitedLabel(null, t.getTime())).toBeNull();
  });
  it("holds a number and its unit together", () => {
    expect(fmtMoney(1720, "EUR")).toBe("1.720\u00a0EUR");
    expect(fmtMoney(147.5, "EUR")).toBe("147,50\u00a0EUR");
    expect(monthsLabel(12)).toBe("12\u00a0luni");
    expect(videosLabel(1)).toBe("1\u00a0clip");
    expect(categoryLabel("weapons")).toBe("arme");
    expect(categoryLabel("social_causes")).toBe("cauze sociale și ONG-uri");
  });
  it("writes durations", () => {
    expect(secondsLabel(47)).toBe("47\u00a0s");
    expect(secondsLabel(125)).toBe("2\u00a0min 05\u00a0s");
    expect(secondsLabel(null)).toBeNull();
  });
});
