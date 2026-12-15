// The pseudo-locale: English text with accented letters, padded and bracketed (ADR-0076).
// "Settings" becomes "[Ŝéţţîñĝš·····]": a text still in plain English on screen is hard-coded,
// a cut bracket reveals truncation, and the accents check the encoding. Placeholders such as
// `{count}` and markup such as `{#link}` stay as they are, so the message keeps working.

const LETTERS: Readonly<Record<string, string>> = {
  a: "á",
  b: "ƀ",
  c: "ç",
  d: "ð",
  e: "é",
  f: "ƒ",
  g: "ĝ",
  h: "ĥ",
  i: "î",
  j: "ĵ",
  k: "ķ",
  l: "ļ",
  m: "ɱ",
  n: "ñ",
  o: "ö",
  p: "þ",
  q: "ǫ",
  r: "ŕ",
  s: "š",
  t: "ţ",
  u: "û",
  v: "ṽ",
  w: "ŵ",
  x: "ẋ",
  y: "ý",
  z: "ž",
  A: "Á",
  B: "Ɓ",
  C: "Ç",
  D: "Ð",
  E: "É",
  F: "Ƒ",
  G: "Ĝ",
  H: "Ĥ",
  I: "Î",
  J: "Ĵ",
  K: "Ķ",
  L: "Ļ",
  M: "Ṁ",
  N: "Ñ",
  O: "Ö",
  P: "Þ",
  Q: "Ǫ",
  R: "Ŕ",
  S: "Ŝ",
  T: "Ţ",
  U: "Û",
  V: "Ṽ",
  W: "Ŵ",
  X: "Ẋ",
  Y: "Ý",
  Z: "Ž",
};

const PADDING = "·";
const PADDING_RATIO = 0.6;
// A `{…}` group is a placeholder or a markup tag; nothing inside it is text.
const PLACEHOLDER = /\{[^{}]*\}/g;

// The pieces of the pseudo-localized text: the text between the groups is changed, the groups
// are kept.
function accented(text: string): string {
  return [...text].map((character) => LETTERS[character] ?? character).join("");
}

function letterCount(text: string): number {
  return [...text.replace(PLACEHOLDER, "")].filter((character) => character in LETTERS).length;
}

export function pseudoLocalize(text: string): string {
  const groups = text.match(PLACEHOLDER) ?? [];
  const pieces = text.split(PLACEHOLDER).map(accented);
  const body = pieces.flatMap((piece, index) => [piece, groups[index] ?? ""]).join("");
  const padding = PADDING.repeat(Math.ceil(letterCount(text) * PADDING_RATIO));
  return `[${body}${padding}]`;
}

export type Variant = Readonly<{
  declarations: readonly string[];
  selectors: readonly string[];
  match: Readonly<Record<string, string>>;
}>;
export type Entry = string | readonly Variant[];
export type Catalog = Readonly<Record<string, Entry | undefined>>;

function pseudoEntry(entry: Entry): Entry {
  if (typeof entry === "string") {
    return pseudoLocalize(entry);
  }
  return entry.map((variant) => ({
    ...variant,
    match: Object.fromEntries(
      Object.entries(variant.match).map(([condition, text]) => [condition, pseudoLocalize(text)]),
    ),
  }));
}

// The keys that start with `$` (the schema) are not messages.
export function pseudoCatalog(catalog: Catalog): Catalog {
  return Object.fromEntries(
    Object.entries(catalog).flatMap(([key, entry]) =>
      entry === undefined ? [] : [[key, key.startsWith("$") ? entry : pseudoEntry(entry)]],
    ),
  );
}
