import { describe, expect, it } from "vitest";
import {
  MOCK_ARTIST,
  MOCK_GROUPS,
  brandsOf,
  canRemember,
  countModes,
  createArtistMockSource,
  differences,
  mockProposal,
  modeForAll,
  parsePrice,
  readAdLook,
  readAssistHealth,
  readDecided,
  readGroups,
  readPending,
  readProposal,
  readRules,
  readToday,
  removeBrandBody,
  songsOf,
  splitFor,
  splitText,
  topArtist,
  usualModes,
  waitingFor,
} from "./artistData";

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
    { song_id: "b", title: "B", artist: "Y feat. X", rights: "to_check", categories: { coffee: "auto", alcohol: "refused", politics: "refused", odd: "maybe" }, price: { base: 300, currency: "EUR", source: "artist" } },
    { song_id: "c", title: "C", artist: "X", rights: "clear", categories: { coffee: "auto", alcohol: "approval", politics: "refused" }, price: { base: 168, currency: "EUR", source: "grid" } },
  ],
  brands: [
    { brand: "Cafea Exemplu", status: "approved", scope: "all", updated_at: "2026-12-12T10:00:00Z" },
    { brand: "Bere Exemplu", account_id: "acc-1", status: "blocked", artist: "X", by: "artist", by_label: "Artistul", updated_at: "2026-12-12T11:00:00Z", from_sale_id: "s_9" },
    { brand: "Fără stare", status: "unknown", scope: "all" },
  ],
};

describe("readRules", () => {
  it("reads categories, modes, prices and brands, and drops what it does not know", () => {
    const r = readRules(rulesBody);
    expect(r.categories.map((c) => c.id)).toEqual(["coffee", "alcohol", "politics"]);
    expect(r.songs).toHaveLength(3);
    expect(r.songs[1]?.categories).toEqual({ coffee: "auto", alcohol: "refused", politics: "refused" });
    expect(r.songs[1]?.price).toEqual({ base: 300, currency: "EUR", source: "artist" });
    expect(r.brands).toHaveLength(2);
    expect(r.brands[0]).toMatchObject({ brand: "Cafea Exemplu", status: "approved", scope: "all", artist: null, account_id: null });
    expect(r.brands[1]).toMatchObject({ brand: "Bere Exemplu", status: "blocked", scope: null, artist: "X", by: "artist", account_id: "acc-1" });
  });

  it("survives an empty or broken body", () => {
    expect(readRules(null)).toEqual({ categories: [], songs: [], brands: [] });
    expect(readRules({ songs: [{ title: "no id" }] }).songs).toEqual([]);
  });
});

describe("one artist", () => {
  const { songs, categories, brands } = readRules(rulesBody);
  const mine = songsOf(songs, "X");

  it("keeps the songs the artist is credited on, a feat. included", () => {
    expect(mine.map((s) => s.song_id)).toEqual(["a", "b", "c"]);
    expect(songsOf(songs, "Y").map((s) => s.song_id)).toEqual(["b"]);
    expect(topArtist(songs)).toBe("X");
  });

  it("is the common mode, or mixed, and says how the songs divide", () => {
    expect(modeForAll(mine, "coffee")).toBe("auto");
    expect(modeForAll(mine, "politics")).toBe("refused");
    expect(modeForAll(mine, "alcohol")).toBe("mixed");
    expect(modeForAll(mine, "missing")).toBe("auto");
    expect(splitFor(mine, "alcohol")).toEqual({ auto: 0, approval: 2, refused: 1 });
    expect(splitText(splitFor(mine, "alcohol"))).toBe("2 pe Doar cu acord, 1 pe Niciodată");
  });

  it("names only what sets a song apart", () => {
    const usual = usualModes(mine, categories);
    expect(usual.alcohol).toBe("approval");
    expect(differences(mine[0]!, usual, categories)).toEqual([]);
    expect(differences(mine[1]!, usual, categories).map((d) => [d.cat.id, d.mode])).toEqual([["alcohol", "refused"]]);
  });

  it("counts a song's modes over the categories", () => {
    expect(countModes(songs[0]!, categories)).toEqual({ auto: 1, approval: 1, refused: 1 });
  });

  it("keeps the artist's brand rows, old and new shape", () => {
    expect(brandsOf(brands, mine, "X").map((b) => b.brand)).toEqual(["Cafea Exemplu", "Bere Exemplu"]);
    expect(brandsOf(brands, songsOf(songs, "Z"), "Z").map((b) => b.brand)).toEqual(["Cafea Exemplu"]);
    expect(removeBrandBody(brands[1]!, "X")).toEqual({ brand: "Bere Exemplu", artist: "X", status: "none", account_id: "acc-1" });
    expect(removeBrandBody(brands[0]!, "X")).toEqual({ brand: "Cafea Exemplu", artist: "X", status: "none", scope: "all" });
  });
});

describe("readPending", () => {
  it("keeps only waiting requests, oldest first, with the reason, the clip and the rule now", () => {
    const list = readPending({
      sales: [
        {
          sale_id: "s2", status: "pending_approval", created_at: "2026-12-12T10:05:00Z", pending_reason: "Așteaptă acordul", video_path: "renders/r_1.mp4",
          price: { amount: 420, currency: "EUR" }, rule_now: "refused", identity: "account", decision: { by: "rules", rule: "approval" }, artist: "X",
        },
        { sale_id: "s1", status: "pending_approval", created_at: "2026-12-12T10:00:00Z", decision: { by: "rules", rule: "rights" }, identity: "account" },
        { sale_id: "s3", status: "draft_issued", created_at: "2026-12-12T09:00:00Z" },
      ],
    });
    expect(list.map((s) => s.sale_id)).toEqual(["s1", "s2"]);
    expect(list[1]?.pending_reason).toBe("Așteaptă acordul");
    expect(list[1]?.video_path).toBe("renders/r_1.mp4");
    expect(list[1]?.price).toEqual({ amount: 420, currency: "EUR" });
    expect(list[1]?.rule_now).toBe("refused");
    expect(list[1]?.artist).toBe("X");
    expect(list[0]?.rule_now).toBeNull();
    expect(canRemember(list[1]!)).toBe(true);
    expect(canRemember(list[0]!)).toBe(false); // waits only for a rights check
  });
});

describe("decisions and figures", () => {
  it("reads who decided", () => {
    expect(readDecided({ sale_id: "s1", status: "draft_issued", licence_id: "SN-2026-0001", decision: { by: "artist", by_label: "Artistul" } }, "s1")).toEqual({
      sale_id: "s1", status: "draft_issued", licence_id: "SN-2026-0001", by: "artist", by_label: "Artistul",
    });
    expect(readDecided(null, "s9")).toEqual({ sale_id: "s9", status: null, licence_id: null, by: null, by_label: null });
  });

  it("trusts today's figures as the artist's only when the engine filtered them", () => {
    const full = readToday({ artist: "X", issued: 3, waiting: 1, refused_by_rules: 2, refused_by_decision: 1, issued_total: { amount: 720, currency: "EUR" } }, "X");
    expect(full).toEqual({ issued: 3, waiting: 1, refused_by_rules: 2, refused_by_decision: 1, issued_total: { amount: 720, currency: "EUR" }, forArtist: true });
    expect(readToday({ issued: 13, waiting: 1, refused_by_rules: 2 }, "X").forArtist).toBe(false); // an older engine: the label's figures
    expect(readToday({ artist: "Y", issued: 1 }, "X").forArtist).toBe(false);
    expect(readToday(null, "X").issued).toBeNull();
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

  it("reads the artist's price within the engine's limits (20 to 20.000)", () => {
    expect(parsePrice("300")).toBe(300);
    expect(parsePrice(" ")).toBeNull();
    expect(parsePrice("0")).toBeUndefined();
    expect(parsePrice("19")).toBeUndefined();
    expect(parsePrice("20")).toBe(20);
    expect(parsePrice("20.000")).toBe(20000);
    expect(parsePrice("1 500")).toBe(1500);
    expect(parsePrice("20001")).toBeUndefined();
    expect(parsePrice("999999")).toBeUndefined();
    expect(parsePrice("12,5")).toBeUndefined();
  });
});

describe("the example source", () => {
  it("decides a request as the artist, issues a draft and remembers the brand for the artist", async () => {
    const src = createArtistMockSource();
    const before = await src.pending();
    const first = before[0]!;
    expect(canRemember(first)).toBe(true);
    const r = await src.decide(first.sale_id, "approve", true, MOCK_ARTIST);
    expect(r.status).toBe("draft_issued");
    expect(r.by).toBe("artist");
    expect(r.licence_id).toMatch(/^SN-2026-\d{4}$/);
    expect((await src.pending()).map((p) => p.sale_id)).not.toContain(first.sale_id);
    const rules = await src.rules(MOCK_ARTIST);
    expect(rules.brands.some((b) => b.brand === first.customer_name && b.status === "approved" && b.artist === MOCK_ARTIST && b.by === "artist")).toBe(true);
    await expect(src.decide(first.sale_id, "refuse", false, MOCK_ARTIST)).rejects.toMatchObject({ status: 409 });
  });

  it("refuses to approve a request whose category is now Niciodată", async () => {
    const src = createArtistMockSource();
    const alcohol = (await src.pending()).find((p) => p.category === "alcohol")!;
    await src.setSong(alcohol.song_id!, { categories: { alcohol: "refused" } });
    expect((await src.pending()).find((p) => p.sale_id === alcohol.sale_id)?.rule_now).toBe("refused");
    await expect(src.decide(alcohol.sale_id, "approve", false, MOCK_ARTIST)).rejects.toMatchObject({ status: 409, code: "rule_now_refused" });
  });

  it("sets a category for one artist's songs only, and a price back to the grid", async () => {
    const src = createArtistMockSource();
    const changed = await src.setAll({ alcohol: "refused" }, MOCK_ARTIST);
    const songs = (await src.rules(null)).songs;
    expect(changed).toBe(songsOf(songs, MOCK_ARTIST).length);
    expect(modeForAll(songsOf(songs, MOCK_ARTIST), "alcohol")).toBe("refused");
    expect(songs.find((s) => s.song_id === "demo-04")?.categories.alcohol).toBe("approval");
    await src.setSong("demo-02", { price_base: null });
    expect((await src.rules(null)).songs.find((s) => s.song_id === "demo-02")?.price.source).toBe("grid");
    await expect(src.setSong("demo-02", { price_base: 5 })).rejects.toMatchObject({ status: 422 });
  });

  it("filters today's figures and brands by artist", async () => {
    const src = createArtistMockSource();
    const t = await src.today(MOCK_ARTIST);
    expect(t.forArtist).toBe(true);
    expect(t.issued).toBe(3);
    expect(t.issued_total).toEqual({ amount: 900, currency: "EUR" });
    const brands = (await src.rules(MOCK_ARTIST)).brands;
    expect(brands.every((b) => b.artist === MOCK_ARTIST)).toBe(true);
  });
});

describe("the model's help", () => {
  const { songs, categories } = readRules(rulesBody);

  it("reads a proposal and drops what it cannot apply", () => {
    const p = readProposal(
      {
        changes: [
          { category: "alcohol", label: "Alcool", from: "mixed", to: "refused", songs: 3 },
          { category: "coffee", from: "auto", to: "auto", songs: 3 },
          { category: "politics", label: "Politică", from: "refused", to: "sometimes" },
          { category: "politics", from: "approval", to: "refused" },
        ],
        unclear: ["ceva neclar", 4],
        summary: "Propun două schimbări.",
        applied: false,
        written_by: "claude",
      },
      categories,
    );
    expect(p.changes).toEqual([
      { category: "alcohol", label: "Alcool", from: "mixed", to: "refused", songs: 3 },
      { category: "politics", label: "Politică", from: "approval", to: "refused", songs: null },
    ]);
    expect(p.unclear).toEqual(["ceva neclar"]);
    expect(p.summary).toBe("Propun două schimbări.");
    expect(readProposal(null)).toEqual({ changes: [], unclear: [], summary: null, written_by: null });
  });

  it("reads what the model saw in an ad", () => {
    expect(readAdLook({ checked: true, summary: "O sticlă.", seen_categories: ["Alcool", { id: "betting", label: "Pariuri" }], warning: "Atenție la alcool." })).toEqual({
      checked: true, summary: "O sticlă.", seen_categories: ["Alcool", "Pariuri"], warning: "Atenție la alcool.", note: null, written_by: null,
      fits_declared: null, declared_category: null,
    });
    expect(readAdLook({ checked: false, note: "O față în cadre." }).checked).toBe(false);
    const fit = readAdLook({ checked: true, summary: "Cote.", fits_declared: false, declared_category: { id: "soft_drinks", label: "Băuturi răcoritoare" } });
    expect(fit.fits_declared).toBe(false);
    expect(fit.declared_category).toBe("Băuturi răcoritoare");
    expect(readAdLook({ checked: false, fits_declared: null, declared_category: { id: "coffee", label: "Cafea" } }).fits_declared).toBeNull();
  });

  it("knows from /api/health whether the help is there", () => {
    expect(readAssistHealth({ extras: { routes_assist: { ok: true } } })).toBe(true);
    expect(readAssistHealth({ extras: { routes_assist: { ok: false, error: "ImportError" } } })).toBe(false);
    expect(readAssistHealth({ extras: { routes_insights: { ok: true } } })).toBe(false);
    expect(readAssistHealth({ status: "ok" })).toBeNull();
  });

  it("the example's stand-in proposes from plain words and says what it did not understand", () => {
    const mine = songsOf(songs, "X");
    const p = mockProposal("Fără politică. Alcoolul doar cu acordul meu. Ceva despre vreme.", mine, categories);
    expect(p.changes.map((c) => [c.category, c.from, c.to])).toEqual([["alcohol", "mixed", "approval"]]);
    expect(p.unclear).toEqual(["Ceva despre vreme"]);
    expect(p.written_by).toBe("example");
  });

  it("the example source answers both", async () => {
    const src = createArtistMockSource();
    expect(await src.assistReady()).toBe(true);
    const look = await src.lookAtAd("s_103");
    expect(look.warning).not.toBeNull();
    const p = await src.proposeRules(MOCK_ARTIST, "Fără pariuri.", []);
    expect(p.changes[0]).toMatchObject({ category: "betting", to: "refused" });
  });
});

describe("category groups", () => {
  it("reads the groups in display order, filling a group from its categories' own field", () => {
    const g = readGroups({
      categories: [
        { id: "coffee", label: "Cafea", group: "food_drink", sensitive: false },
        { id: "alcohol", label: "Alcool", group: "sensitive", sensitive: true },
        { id: "other", label: "Altele", group: null, sensitive: false },
      ],
      category_groups: [
        { id: "food_drink", label: "Mâncare și băuturi", sensitive: false, description: null, categories: ["coffee"] },
        { id: "sensitive", label: "Categorii sensibile", sensitive: true, description: "Atenție la acestea." },
        { label: "fără id" },
      ],
    });
    expect(g).toEqual([
      { id: "food_drink", label: "Mâncare și băuturi", sensitive: false, description: null, categories: ["coffee"] },
      { id: "sensitive", label: "Categorii sensibile", sensitive: true, description: "Atenție la acestea.", categories: ["alcohol"] },
    ]);
  });

  it("is null on an older server, so the board stays flat", () => {
    expect(readGroups({ categories: [{ id: "coffee", label: "Cafea" }] })).toBeNull();
    expect(readGroups({ category_groups: [] })).toBeNull();
    expect(readGroups(null)).toBeNull();
  });

  it("the example has 34 categories in 7 groups, Altele in none", async () => {
    const src = createArtistMockSource();
    const cats = (await src.rules(null)).categories;
    expect(cats).toHaveLength(34);
    const groups = (await src.groups())!;
    expect(groups.map((g) => g.categories.length)).toEqual([5, 3, 4, 6, 3, 3, 9]);
    const grouped = new Set(groups.flatMap((g) => g.categories));
    expect(cats.filter((c) => !grouped.has(c.id)).map((c) => c.id)).toEqual(["other"]);
    expect(MOCK_GROUPS.filter((g) => g.sensitive).map((g) => g.label)).toEqual(["Categorii sensibile"]);
  });
});
