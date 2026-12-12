import { describe, expect, it } from "vitest";
import { countModes, createArtistMockSource, modeForAll, parsePrice, readPending, readRules, waitingFor } from "./artistData";

const rulesBody = {
  example: true,
  categories: [
    { id: "coffee", label: "Cafea" },
    { id: "alcohol", label: "Alcool" },
    { id: "politics", label: "Politică" },
  ],
  modes: [
    { id: "auto", label: "Automat" },
    { id: "approval", label: "Doar cu acord" },
    { id: "refused", label: "Niciodată" },
  ],
  songs: [
    { song_id: "a", title: "A", artist: "X", rights: "clear", categories: { coffee: "auto", alcohol: "approval", politics: "refused" }, price: { base: 168, currency: "EUR", source: "grid" } },
    { song_id: "b", title: "B", artist: "Y", rights: "to_check", categories: { coffee: "auto", alcohol: "refused", politics: "refused", odd: "maybe" }, price: { base: 300, currency: "EUR", source: "artist" } },
  ],
  brands: [
    { brand: "Cafea Exemplu", status: "approved", scope: "all", updated_at: "2026-12-12T10:00:00Z" },
    { brand: "Fără stare", status: "unknown", scope: "all" },
  ],
};

describe("readRules", () => {
  it("reads categories, modes, prices and brands, and drops what it does not know", () => {
    const r = readRules(rulesBody);
    expect(r.categories.map((c) => c.id)).toEqual(["coffee", "alcohol", "politics"]);
    expect(r.songs).toHaveLength(2);
    expect(r.songs[1]?.categories).toEqual({ coffee: "auto", alcohol: "refused", politics: "refused" });
    expect(r.songs[1]?.price).toEqual({ base: 300, currency: "EUR", source: "artist" });
    expect(r.brands).toEqual([{ brand: "Cafea Exemplu", status: "approved", scope: "all" }]);
  });

  it("survives an empty or broken body", () => {
    expect(readRules(null)).toEqual({ categories: [], songs: [], brands: [] });
    expect(readRules({ songs: [{ title: "no id" }] }).songs).toEqual([]);
  });
});

describe("one industry across all songs", () => {
  const { songs, categories } = readRules(rulesBody);
  it("is the common mode, or mixed", () => {
    expect(modeForAll(songs, "coffee")).toBe("auto");
    expect(modeForAll(songs, "politics")).toBe("refused");
    expect(modeForAll(songs, "alcohol")).toBe("mixed");
    expect(modeForAll(songs, "missing")).toBe("auto");
  });

  it("counts a song's modes over the categories", () => {
    expect(countModes(songs[0]!, categories)).toEqual({ auto: 1, approval: 1, refused: 1 });
  });
});

describe("readPending", () => {
  it("keeps only waiting requests, oldest first, with the reason and the clip", () => {
    const list = readPending({
      sales: [
        { sale_id: "s2", status: "pending_approval", created_at: "2026-12-12T10:05:00Z", pending_reason: "Așteaptă acordul", video_path: "renders/r_1.mp4", price: { amount: 420, currency: "EUR" } },
        { sale_id: "s1", status: "pending_approval", created_at: "2026-12-12T10:00:00Z" },
        { sale_id: "s3", status: "draft_issued", created_at: "2026-12-12T09:00:00Z" },
      ],
    });
    expect(list.map((s) => s.sale_id)).toEqual(["s1", "s2"]);
    expect(list[1]?.pending_reason).toBe("Așteaptă acordul");
    expect(list[1]?.video_path).toBe("renders/r_1.mp4");
    expect(list[1]?.price).toEqual({ amount: 420, currency: "EUR" });
  });
});

describe("words", () => {
  it("says how long a request has waited", () => {
    const now = Date.parse("2026-12-12T12:00:00Z");
    expect(waitingFor("2026-12-12T11:59:40Z", now)).toBe("acum");
    expect(waitingFor("2026-12-12T11:56:00Z", now)).toBe("de 4 min");
    expect(waitingFor("2026-12-12T09:00:00Z", now)).toBe("de 3 h");
    expect(waitingFor(null, now)).toBeNull();
  });

  it("reads the artist's price", () => {
    expect(parsePrice("300")).toBe(300);
    expect(parsePrice(" ")).toBeNull();
    expect(parsePrice("0")).toBeUndefined();
    expect(parsePrice("12,5")).toBeUndefined();
  });
});

describe("the example source", () => {
  it("decides a request, issues a draft and remembers the brand", async () => {
    const src = createArtistMockSource();
    const before = await src.pending();
    const first = before[0]!;
    const r = await src.decide(first.sale_id, "approve", true);
    expect(r.status).toBe("draft_issued");
    expect(r.licence_id).toMatch(/^SN-2026-\d{4}$/);
    expect((await src.pending()).map((p) => p.sale_id)).not.toContain(first.sale_id);
    const rules = await src.rules();
    expect(rules.brands).toContainEqual({ brand: first.customer_name, status: "approved", scope: first.song_id });
    await expect(src.decide(first.sale_id, "refuse", false)).rejects.toMatchObject({ status: 409 });
  });

  it("sets an industry for every song and a price back to the grid", async () => {
    const src = createArtistMockSource();
    await src.setAll({ alcohol: "refused" });
    expect(modeForAll((await src.rules()).songs, "alcohol")).toBe("refused");
    await src.setSong("demo-02", { price_base: null });
    expect((await src.rules()).songs.find((s) => s.song_id === "demo-02")?.price.source).toBe("grid");
  });
});
