/**
 * People helpers: the relationships, and the order names are suggested in when naming a face
 * (T51, owner 2026-11-29: Family first, then Friends and the rest, A to Z within each).
 */
import type { PersonItem } from "../../types";

/** The relationships, in the order people are grouped: closest first. */
export const RELATIONSHIPS = ["Family", "Friends", "Relatives", "Colleagues", "Acquaintances"];

/** Older relationship words some people still carry, and the group they belong to. */
const OLDER_WORDS: Record<string, string> = {
  Spouse: "Family",
  Wife: "Family",
  Husband: "Family",
  Partner: "Family",
  Child: "Family",
  Son: "Family",
  Daughter: "Family",
  Parent: "Family",
  Mother: "Family",
  Father: "Family",
  Sibling: "Family",
  Brother: "Family",
  Sister: "Family",
  "Extended Family": "Relatives",
  Relative: "Relatives",
  Friend: "Friends",
  Colleague: "Colleagues",
  Acquaintance: "Acquaintances",
};

/** The group a person is listed under. No relationship counts as Friends, as on the person page. */
export function relationshipGroup(relationship?: string | null): string {
  const value = (relationship ?? "").trim();
  if (!value) return "Friends";
  if (RELATIONSHIPS.includes(value)) return value;
  return OLDER_WORDS[value] ?? "Other";
}

export interface NameGroup {
  title: string;
  people: PersonItem[];
}

const byName = (a: PersonItem, b: PersonItem) => a.name.localeCompare(b.name, undefined, { sensitivity: "base" });

/**
 * Names to suggest for what has been typed so far, grouped Family, Friends, Relatives,
 * Colleagues, Acquaintances (then anything else), A to Z within each group. While typing, only
 * names containing the text are kept, and in each group names with a word starting with it
 * come first ("ra" puts Rahul before Tara).
 */
export function suggestNames(people: PersonItem[], typed: string): NameGroup[] {
  const text = typed.trim().toLowerCase();
  const wordStarts = (p: PersonItem) => p.name.toLowerCase().split(/\s+/).some((word) => word.startsWith(text));
  const groups = new Map<string, PersonItem[]>();
  for (const person of people) {
    if (text && !person.name.toLowerCase().includes(text)) continue;
    const title = relationshipGroup(person.relationship_type);
    groups.set(title, [...(groups.get(title) ?? []), person]);
  }
  return [...RELATIONSHIPS, "Other"]
    .filter((title) => groups.has(title))
    .map((title) => ({
      title,
      people: [...groups.get(title)!].sort((a, b) => (text ? Number(!wordStarts(a)) - Number(!wordStarts(b)) : 0) || byName(a, b)),
    }));
}
