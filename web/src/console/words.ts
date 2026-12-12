// Romanian words and number formats for the console. Unknown codes fall back to the raw value.

export const DASH = "—";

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

const CATEGORY: Record<string, string> = {
  coffee: "cafea",
  betting: "pariuri",
  alcohol: "alcool",
  tobacco: "tutun",
  politics: "politică",
  fashion: "modă",
  food: "mâncare",
  beverages: "băuturi",
  tech: "tehnologie",
  cosmetics: "cosmetice",
  sport: "sport",
  sports: "sport",
  auto: "auto",
  finance: "finanțe",
  telecom: "telecom",
  travel: "turism",
  retail: "comerț",
  pharma: "farma",
  gaming: "jocuri",
  snacks: "dulciuri și snacks",
  beauty: "cosmetice",
  fitness: "sport și fitness",
  automotive: "auto",
  kids: "produse pentru copii",
  home: "casă și decorațiuni",
  health: "sănătate și farmacie",
  events: "evenimente și festivaluri",
  energy_drinks: "băuturi energizante",
  soft_drinks: "băuturi răcoritoare",
  other: "alt domeniu",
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

export const RIGHTS: Record<string, string> = {
  clear: "clar",
  to_check: "de verificat",
  excluded: "exclus",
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
  `${(Math.abs(amount - Math.round(amount)) < 0.005 ? moneyInt : moneyDec).format(amount)} ${currency}`;
export const fmtPct = (share: number) => `${pctFmt.format(share * 100)}%`;

export function fmtTime(iso: string | null): string {
  if (!iso) return DASH;
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return DASH;
  return d.toLocaleTimeString("ro-RO", { hour: "2-digit", minute: "2-digit", second: "2-digit" });
}

/** "1 cerere" / "2 cereri" / "20 de cereri" with Romanian plural rules. */
export function plural(n: number, one: string, few: string, many: string): string {
  if (n === 1) return one;
  const r = n % 100;
  return n === 0 || (r >= 1 && r <= 19) ? few : many;
}

export function videosLabel(n: number | null): string | null {
  if (n === null) return null;
  return `${fmtInt(n)} ${plural(n, "videoclip", "videoclipuri", "de videoclipuri")}`;
}

export function monthsLabel(n: number | null): string | null {
  if (n === null) return null;
  return `${fmtInt(n)} ${plural(n, "lună", "luni", "de luni")}`;
}

/** "Refuzat: artistul nu acceptă pariuri", without doubling a "Refuzat" the API already wrote. */
export function refusalText(reason: string | null): string {
  if (!reason) return "Refuzat: regula artistului";
  const r = reason.trim();
  return /^refuzat/i.test(r) ? r : `Refuzat: ${r}`;
}

const STATUS: Record<string, string> = {
  draft_issued: "Draft emis",
  pending_approval: "Așteaptă acordul",
  refused: "Refuzat",
  revoked: "Draft retras",
  lead: "Pregătită pentru parteneriate",
};

export const statusText = (status: string | null) => (status ? STATUS[status] ?? status : DASH);

/** Who did a step of the trail, as a phrase after the step ("Aprobată, de casa de discuri"). */
const BY: Record<string, string> = {
  label: "de casa de discuri",
  rules: "automat, după regulile artistului",
  brand: "de brand",
  artist: "de artist",
};

export const byLabel = (by: string | null) => (by ? BY[by] ?? by : null);

/** "47 s", "2 min 05 s". */
export function secondsLabel(n: number | null): string | null {
  if (n === null || !Number.isFinite(n) || n < 0) return null;
  const s = Math.round(n);
  if (s < 60) return `${s} s`;
  const m = Math.floor(s / 60);
  if (m < 60) return `${m} min ${String(s % 60).padStart(2, "0")} s`;
  return `${Math.floor(m / 60)} h ${String(m % 60).padStart(2, "0")} min`;
}
