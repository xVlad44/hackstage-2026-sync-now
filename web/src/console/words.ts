// Romanian words and number formats for the console. Unknown codes fall back to the raw value. A number and its
// unit are held together by a non-breaking space (NBSP), so "12 luni" or "1.720 EUR" never splits across lines.

export const DASH = "—";
export const NBSP = "\u00a0";

const KIND: Record<string, string> = {
  local_brand: "Brand local",
  festival_sponsor: "Sponsor de festival",
  creator_brand_deal: "Colaborare creator–brand",
  agency: "Agenție",
};

const KIND_PLURAL: Record<string, string> = {
  local_brand: "Branduri locale",
  festival_sponsor: "Sponsori de festival",
  creator_brand_deal: "Colaborări creator–brand",
  agency: "Agenții",
};

/** Every category the engine has (api/commerce/labels.py CATEGORIES), its label in lower case, so a sentence can
 *  carry it ("niciodată alcool, arme"). Older ids the engine no longer sends stay for rows saved earlier. */
const CATEGORY: Record<string, string> = {
  coffee: "cafea",
  food: "mâncare și restaurante",
  snacks: "dulciuri și snacks",
  soft_drinks: "băuturi răcoritoare",
  energy_drinks: "băuturi energizante",
  fashion: "modă",
  beauty: "cosmetice",
  fitness: "sport și fitness",
  retail: "magazine și supermarketuri",
  home: "casă și decorațiuni",
  kids: "produse pentru copii",
  pets: "animale de companie",
  tech: "tehnologie",
  telecom: "telefonie și internet",
  finance: "bănci și finanțe",
  gaming: "jocuri video",
  education: "educație și cursuri",
  real_estate: "imobiliare",
  automotive: "auto",
  travel: "turism",
  events: "evenimente și festivaluri",
  health: "sănătate și farmacie",
  supplements: "suplimente alimentare",
  weight_loss: "slăbit și diete",
  alcohol: "alcool",
  tobacco: "tutun și vape",
  betting: "pariuri și jocuri de noroc",
  politics: "politică",
  adult: "conținut pentru adulți",
  weapons: "arme",
  religion: "religie",
  social_causes: "cauze sociale și ONG-uri",
  crypto: "criptomonede și investiții",
  other: "altele",
  // older ids
  beverages: "băuturi",
  cosmetics: "cosmetice",
  sport: "sport",
  sports: "sport",
  auto: "auto",
  pharma: "farma",
  causes: "cauze sociale și ONG-uri",
  medical: "clinici și servicii medicale",
  wellness: "wellness și suplimente",
  apps: "aplicații și servicii online",
};

const PLATFORM: Record<string, string> = {
  tiktok: "TikTok",
  instagram: "Instagram",
  instagram_reels: "Instagram",
  youtube: "YouTube",
  youtube_shorts: "YouTube Shorts",
  facebook: "Facebook",
  snapchat: "Snapchat",
};

const TERRITORY: Record<string, string> = {
  RO: "România",
  EU: "UE",
  CEE: "Europa Centrală și de Est",
  WORLD: "global",
  WORLDWIDE: "global",
  GLOBAL: "global",
};

const TIER: Record<string, string> = {
  hit: "hit",
  new_release: "lansare nouă",
  catalogue: "catalog",
  catalog: "catalog",
};

/** A song's rights, as the console says them: never "clar". */
export const RIGHTS: Record<string, string> = {
  clear: "verificate",
  to_check: "de verificat",
  excluded: "scoasă din catalog",
};

export const kindLabel = (k: string | null) => (k ? KIND[k] ?? k : DASH);
export const kindPlural = (k: string) => KIND_PLURAL[k] ?? k;
export const categoryLabel = (c: string | null) => (c ? CATEGORY[c] ?? c : DASH);
export const platformLabel = (p: string) => PLATFORM[p.toLowerCase()] ?? p;
export const territoryLabel = (t: string | null) => (t ? TERRITORY[t.toUpperCase()] ?? t : null);
export const tierLabel = (t: string | null) => (t ? TIER[t] ?? t : DASH);
export const rightsLabel = (r: string | null) => (r ? RIGHTS[r] ?? r : DASH);

const intFmt = new Intl.NumberFormat("ro-RO", { maximumFractionDigits: 0 });
const moneyInt = new Intl.NumberFormat("ro-RO", { maximumFractionDigits: 0 });
const moneyDec = new Intl.NumberFormat("ro-RO", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const pctFmt = new Intl.NumberFormat("ro-RO", { maximumFractionDigits: 1 });

export const fmtInt = (n: number | null | undefined) => (n === null || n === undefined ? DASH : intFmt.format(n));
export const fmtMoney = (amount: number, currency: string) =>
  `${fmtAmount(amount)}${NBSP}${currency}`;
/** The number of a price without its currency: "147,50", "149". */
export const fmtAmount = (amount: number) =>
  (Math.abs(amount - Math.round(amount)) < 0.005 ? moneyInt : moneyDec).format(amount);
export const fmtPct = (share: number) => `${pctFmt.format(share * 100)}%`;

/** "15:22:03", or "15:22" without the seconds. */
export function fmtTime(iso: string | null, seconds = true): string {
  if (!iso) return DASH;
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return DASH;
  return d.toLocaleTimeString("ro-RO", seconds ? { hour: "2-digit", minute: "2-digit", second: "2-digit" } : { hour: "2-digit", minute: "2-digit" });
}

const MONTHS = ["ian", "feb", "mar", "apr", "mai", "iun", "iul", "aug", "sept", "oct", "nov", "dec"];

/** The console's one way to say when: "15:22:03" today, "11 dec, 15:22" another day ("11 dec 2025, 15:22"
 *  another year). `seconds: false` (the sales table): "15:22" today. */
export function fmtWhen(iso: string | null, now = new Date(), seconds = true): string {
  if (!iso) return DASH;
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return DASH;
  const sameYear = d.getFullYear() === now.getFullYear();
  if (sameYear && d.getMonth() === now.getMonth() && d.getDate() === now.getDate()) return fmtTime(iso, seconds);
  const hm = d.toLocaleTimeString("ro-RO", { hour: "2-digit", minute: "2-digit" });
  return `${d.getDate()} ${MONTHS[d.getMonth()] ?? ""}${sameYear ? "" : ` ${d.getFullYear()}`}, ${hm}`;
}

const MONTHS_DOT = ["ian.", "feb.", "mar.", "apr.", "mai", "iun.", "iul.", "aug.", "sept.", "oct.", "nov.", "dec."];

/** A calendar day with its year: "12 dec. 2026". A bare "2026-12-12" is read as that day here, not in UTC. */
export function fmtDay(iso: string | null): string | null {
  if (!iso) return null;
  const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(iso);
  const d = m ? new Date(Number(m[1]), Number(m[2]) - 1, Number(m[3])) : new Date(iso);
  if (Number.isNaN(d.getTime())) return null;
  return `${d.getDate()} ${MONTHS_DOT[d.getMonth()] ?? ""} ${d.getFullYear()}`;
}

/** "Așteaptă de 12 min" from the moment a request arrived. */
export function waitedLabel(iso: string | null, now: number): string | null {
  if (!iso) return null;
  const t = new Date(iso).getTime();
  if (Number.isNaN(t)) return null;
  const s = Math.max(0, Math.floor((now - t) / 1000));
  if (s < 60) return "Așteaptă de mai puțin de un minut";
  const m = Math.floor(s / 60);
  if (m < 60) return `Așteaptă de ${m}${NBSP}min`;
  const h = Math.floor(m / 60);
  if (h < 24) return `Așteaptă de ${h}${NBSP}h ${String(m % 60).padStart(2, "0")}${NBSP}min`;
  const days = Math.floor(h / 24);
  return `Așteaptă de ${days}${NBSP}${plural(days, "zi", "zile", "de zile")}`;
}

/** "1 cerere" / "2 cereri" / "20 de cereri" with Romanian plural rules. */
export function plural(n: number, one: string, few: string, many: string): string {
  if (n === 1) return one;
  const r = n % 100;
  return n === 0 || (r >= 1 && r <= 19) ? few : many;
}

export function videosLabel(n: number | null): string | null {
  if (n === null) return null;
  return `${fmtInt(n)}${NBSP}${plural(n, "clip", "clipuri", "de clipuri")}`;
}

export function monthsLabel(n: number | null): string | null {
  if (n === null) return null;
  return `${fmtInt(n)}${NBSP}${plural(n, "lună", "luni", "de luni")}`;
}

/** "Refuzată: artistul nu acceptă pariuri". The request is feminine ("cererea"), so a "Refuzat" the server wrote
 *  becomes "Refuzată", and it is never doubled. */
export function refusalText(reason: string | null): string {
  if (!reason) return "Refuzată: regula artistului";
  const r = reason.trim();
  const m = /^refuzat[ăa]?(?=[\s:,.]|$)/i.exec(r);
  return m ? `Refuzată${r.slice(m[0].length)}` : `Refuzată: ${r}`;
}

const STATUS: Record<string, string> = {
  draft_issued: "Draft emis",
  pending_approval: "Așteaptă acordul",
  refused: "Refuzată",
  revoked: "Draft retras",
  lead: "Pregătită pentru echipa de parteneriate",
};

export const statusText = (status: string | null) => (status ? STATUS[status] ?? status : DASH);

/** Who did a step of the trail, as a phrase after the step ("Aprobată, de casa de discuri"). */
const BY: Record<string, string> = {
  label: "de casa de discuri",
  rules: "automat, după regulile artistului",
  brand: "de brand",
  artist: "de artist",
};

export const byLabel = (by: string | null) => (by ? BY[by] ?? null : null);

/** Who decided a request, as a line of its own ("decision.by"; the engine's `by_label` wins when it sends one). */
const DECIDED_BY: Record<string, string> = {
  label: "Casa de discuri, în consolă",
  artist: "Artistul, în consola artistului",
  rules: "Regulile artistului, automat",
};

export const decidedByText = (by: string | null) => (by ? DECIDED_BY[by] ?? null : null);

/** "Aprobată de artist" / "Refuzată de casa de discuri", for a request a person decided. */
export function personDecisionText(by: string | null, status: string | null): string | null {
  if (by !== "label" && by !== "artist") return null;
  const who = by === "label" ? "de casa de discuri" : "de artist";
  if (status === "refused") return `Refuzată ${who}`;
  if (status === "draft_issued" || status === "revoked") return `Aprobată ${who}`;
  return null;
}

/** "Casa de discuri" -> "casa de discuri" inside a sentence; leaves "INNA" or "AI" alone. */
export function lowerFirst(s: string): string {
  const a = s.charAt(0);
  const b = s.charAt(1);
  return b && b === b.toLowerCase() && b !== b.toUpperCase() ? a.toLowerCase() + s.slice(1) : s;
}

/** "47 s", "2 min 05 s". */
export function secondsLabel(n: number | null): string | null {
  if (n === null || !Number.isFinite(n) || n < 0) return null;
  const s = Math.round(n);
  if (s < 60) return `${s}${NBSP}s`;
  const m = Math.floor(s / 60);
  if (m < 60) return `${m}${NBSP}min ${String(s % 60).padStart(2, "0")}${NBSP}s`;
  return `${Math.floor(m / 60)}${NBSP}h ${String(m % 60).padStart(2, "0")}${NBSP}min`;
}
