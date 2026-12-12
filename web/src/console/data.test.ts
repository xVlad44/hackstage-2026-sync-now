import { describe, expect, it } from "vitest";
import { deriveSummary, mergeSummary, readCatalogue, readSales, readSummary } from "./data";
import { plural, refusalText } from "./words";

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

  it("survives missing and wrong fields", () => {
    const [s] = readSales([{ sale_id: 7, price: "x", split: { master: 1 } }]);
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
});

describe("console words", () => {
  it("uses Romanian plurals", () => {
    expect(plural(1, "cerere", "cereri", "de cereri")).toBe("cerere");
    expect(plural(0, "cerere", "cereri", "de cereri")).toBe("cereri");
    expect(plural(5, "cerere", "cereri", "de cereri")).toBe("cereri");
    expect(plural(20, "cerere", "cereri", "de cereri")).toBe("de cereri");
    expect(plural(101, "cerere", "cereri", "de cereri")).toBe("cereri");
  });
  it("names the rule in a refusal once", () => {
    expect(refusalText("artistul nu acceptă pariuri")).toBe("Refuzat: artistul nu acceptă pariuri");
    expect(refusalText("Refuzat: artistul nu acceptă pariuri")).toBe("Refuzat: artistul nu acceptă pariuri");
  });
});
