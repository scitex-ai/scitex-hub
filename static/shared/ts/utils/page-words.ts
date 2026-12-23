/**
 * Short words in the page's language, as the page states them
 * ({% page_words_json %}, project_app/templatetags/page_words.py, which lists
 * every word used here). A page that states none shows them in English.
 */

const read = new WeakMap<Element, Record<string, string>>();

/** *english* in the page's language. */
export function word(english: string, doc: Document = document): string {
  const element = doc.getElementById("stx-page-words");
  if (!element) return english;
  let words = read.get(element);
  if (!words) {
    try {
      words = JSON.parse(element.textContent ?? "") as Record<string, string>;
    } catch {
      words = {};
    }
    read.set(element, words);
  }
  return Object.hasOwn(words, english) ? words[english] : english;
}
