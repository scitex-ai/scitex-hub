/**
 * The levels of material grades this Hub uses, as the page states them
 * ({% grade_levels_json %}, project_app/templatetags/grade_tags.py). They are
 * the host's configuration: no list of them is kept here.
 */

export interface GradeLevel {
  id: string;
  /** Its number on the scale from 1 to 8. */
  step: number;
  /** Its name for people, in the page's language. */
  name: string;
}

type TextKey =
  | "fileLowest"
  | "folderLowest"
  | "file"
  | "folder"
  | "clearance"
  | "tagLowest"
  | "tag";

interface PageLevels {
  /** Lowest to highest. */
  levels: GradeLevel[];
  /** The level of a material nobody graded. */
  unmarked: string;
  texts: Partial<Record<TextKey, string>>;
}

const NONE: PageLevels = { levels: [], unmarked: "", texts: {} };
/** Read once per element: a file tree asks for every row. */
const read = new WeakMap<Element, PageLevels>();

function page(doc: Document): PageLevels {
  const element = doc.getElementById("stx-grade-levels");
  if (!element) return NONE;
  let found = read.get(element);
  if (!found) {
    try {
      found = { ...NONE, ...JSON.parse(element.textContent ?? "") } as PageLevels;
    } catch {
      found = NONE;
    }
    read.set(element, found);
  }
  return found;
}

export function gradeLevels(doc: Document = document): GradeLevel[] {
  return page(doc).levels;
}

export function unmarkedLevel(doc: Document = document): string {
  return page(doc).unmarked;
}

function levelOf(id: string | undefined, doc: Document): GradeLevel | undefined {
  return gradeLevels(doc).find((level) => level.id === id);
}

/** The step of a material's grade; one the page does not know is the highest. */
export function materialStep(id: string | undefined, doc: Document = document): number {
  const levels = gradeLevels(doc);
  return (levelOf(id, doc) ?? levels[levels.length - 1])?.step ?? Infinity;
}

/** The step an AI is cleared for; a level the page does not know is the lowest. */
export function clearanceStep(id: string | undefined, doc: Document = document): number {
  return (levelOf(id, doc) ?? gradeLevels(doc)[0])?.step ?? 0;
}

/** A level's name for people; the id itself when the page does not know it. */
export function levelName(id: string, doc: Document = document): string {
  return levelOf(id, doc)?.name ?? id;
}

/** The name as a menu shows it: a bare id gets a capital, a host's name stays. */
export function levelTitle(id: string, doc: Document = document): string {
  const name = levelName(id, doc);
  return name === id ? name.charAt(0).toUpperCase() + name.slice(1) : name;
}

/** The page's sentence about a level, in its language. */
export function levelText(key: TextKey, id: string, doc: Document = document): string {
  const words: Record<string, string> = {
    title: levelTitle(id, doc),
    name: levelName(id, doc),
  };
  return (page(doc).texts[key] ?? "%(name)s").replace(
    /%\((title|name)\)s/g,
    (_match, word: string) => words[word],
  );
}

/** A globe for the lowest level, a lock for the highest, a building between. */
export function levelIcon(id: string, doc: Document = document): string {
  const levels = gradeLevels(doc);
  const step = materialStep(id, doc);
  if (step === levels[0]?.step) return "fa-globe";
  return step < materialStep(undefined, doc) ? "fa-building" : "fa-lock";
}
