// Warning, public domain only, send only book ids

export type Book = { id: number; title: string; author: string };

// Shelf of commonly taught classics
const SHELF = `
1513|Romeo and Juliet|William Shakespeare
1533|Macbeth|William Shakespeare
1524|Hamlet|William Shakespeare
1522|Julius Caesar|William Shakespeare
1531|Othello|William Shakespeare
1514|A Midsummer Night's Dream|William Shakespeare
1515|The Merchant of Venice|William Shakespeare
1519|Much Ado about Nothing|William Shakespeare
23042|The Tempest|William Shakespeare
1041|Shakespeare's Sonnets|William Shakespeare
84|Frankenstein|Mary Shelley
345|Dracula|Bram Stoker
1342|Pride and Prejudice|Jane Austen
161|Sense and Sensibility|Jane Austen
158|Emma|Jane Austen
1260|Jane Eyre|Charlotte Brontë
768|Wuthering Heights|Emily Brontë
1400|Great Expectations|Charles Dickens
46|A Christmas Carol|Charles Dickens
98|A Tale of Two Cities|Charles Dickens
730|Oliver Twist|Charles Dickens
76|Adventures of Huckleberry Finn|Mark Twain
74|The Adventures of Tom Sawyer|Mark Twain
64317|The Great Gatsby|F. Scott Fitzgerald
25344|The Scarlet Letter|Nathaniel Hawthorne
2701|Moby Dick|Herman Melville
11231|Bartleby, the Scrivener|Herman Melville
215|The Call of the Wild|Jack London
910|White Fang|Jack London
73|The Red Badge of Courage|Stephen Crane
2147|The Works of Edgar Allan Poe, Volume 1|Edgar Allan Poe
2148|The Works of Edgar Allan Poe, Volume 2|Edgar Allan Poe
41|The Legend of Sleepy Hollow|Washington Irving
7256|The Gift of the Magi|O. Henry
2776|The Four Million|O. Henry
1952|The Yellow Wallpaper|Charlotte Perkins Gilman
160|The Awakening|Kate Chopin
375|An Occurrence at Owl Creek Bridge|Ambrose Bierce
36|The War of the Worlds|H. G. Wells
35|The Time Machine|H. G. Wells
5230|The Invisible Man|H. G. Wells
43|The Strange Case of Dr. Jekyll and Mr. Hyde|Robert Louis Stevenson
120|Treasure Island|Robert Louis Stevenson
174|The Picture of Dorian Gray|Oscar Wilde
844|The Importance of Being Earnest|Oscar Wilde
902|The Happy Prince|Oscar Wilde
1661|The Adventures of Sherlock Holmes|Arthur Conan Doyle
2852|The Hound of the Baskervilles|Arthur Conan Doyle
11|Alice's Adventures in Wonderland|Lewis Carroll
16|Peter Pan|J. M. Barrie
113|The Secret Garden|Frances Hodgson Burnett
514|Little Women|Louisa May Alcott
45|Anne of Green Gables|L. M. Montgomery
55|The Wonderful Wizard of Oz|L. Frank Baum
236|The Jungle Book|Rudyard Kipling
829|Gulliver's Travels|Jonathan Swift
1080|A Modest Proposal|Jonathan Swift
521|Robinson Crusoe|Daniel Defoe
1727|The Odyssey|Homer
6130|The Iliad|Homer
2554|Crime and Punishment|Fyodor Dostoyevsky
13437|Best Russian Short Stories|various authors
2542|A Doll's House|Henrik Ibsen
135|Les Misérables|Victor Hugo
1184|The Count of Monte Cristo|Alexandre Dumas
164|Twenty Thousand Leagues under the Sea|Jules Verne
219|Heart of Darkness|Joseph Conrad
2814|Dubliners|James Joyce
209|The Turn of the Screw|Henry James
4517|Ethan Frome|Edith Wharton
242|My Antonia|Willa Cather
416|Winesburg, Ohio|Sherwood Anderson
140|The Jungle|Upton Sinclair
23|Narrative of the Life of Frederick Douglass|Frederick Douglass
11030|Incidents in the Life of a Slave Girl|Harriet Jacobs
408|The Souls of Black Folk|W. E. B. Du Bois
203|Uncle Tom's Cabin|Harriet Beecher Stowe
205|Walden|Henry David Thoreau
1322|Leaves of Grass|Walt Whitman
2591|Grimms' Fairy Tales|the Brothers Grimm
1429|The Garden Party|Katherine Mansfield
`;

export const BOOKS: Book[] = SHELF.trim().split("\n").map((line) => {
  const [id, title, author] = line.split("|");
  return { id: Number(id), title, author };
});

export const shelfText = (): string =>
  BOOKS.map((b) => `${b.id}: ${b.title}, ${b.author}`).join("\n");

// Mirror first, it welcomes programs
const SOURCES = [
  (id: number) => `https://gutenberg.pglaf.org/cache/epub/${id}/pg${id}.txt`,
  (id: number) => `https://www.gutenberg.org/cache/epub/${id}/pg${id}.txt`,
];
const FETCH_MS = 14_000;
const MAX_CHARS = 1_600_000;
const PASSAGE_WORDS = 750;
const LEAST_WORDS = 250;

const WORDY = /[a-z0-9]+/g;
const plainText = (text: string): string =>
  text.normalize("NFD").replace(/[\u0300-\u036f]/g, "").replace(/[’‘]/g, "'").toLowerCase();
const words = (text: string): string[] => plainText(text).match(WORDY) ?? [];

export function rightBook(raw: string, book: Book): boolean {
  const title = raw.slice(0, 6000).match(/^Title:\s*(.+(?:\r?\n[ \t]+.+)*)/m)?.[1] ?? "";
  const found = new Set(words(title));
  const wanted = words(book.title).filter((w) => w.length > 3);
  return wanted.length > 0 && wanted.every((w) => found.has(w));
}

// Drop licence and picture notes
export function bodyOf(raw: string): string[] {
  const text = raw.replace(/\r/g, "");
  const start = text.match(/\*\*\* ?START OF TH.*?\*\*\*/s);
  const end = text.search(/\*\*\* ?END OF TH/);
  const from = start ? (start.index ?? 0) + start[0].length : 0;
  return text.slice(from, end > from ? end : undefined)
    .replace(/\[Illustration[^\]]*\]/g, "")
    .split(/\n\s*\n/)
    .map((p) => p.trim())
    .filter(Boolean);
}

const count = (text: string): number => text.split(/\s+/).filter(Boolean).length;
const heading = (p: string): boolean => count(p) <= 12 && !/[.,;:"”]$/.test(p.replace(/^[IVXLC\d]+\.?$/, ""));

// Best stretch of whole paragraphs
export function passage(paragraphs: string[], section: string, keywords: string[]): string {
  // Find the story's heading
  const wanted = words(section).join(" ");
  let from = -1;
  if (wanted) {
    paragraphs.forEach((p, i) => {
      if (count(p) > 14 || !words(p).join(" ").includes(wanted)) return;
      // Skip the contents list
      const next = paragraphs.slice(i + 1, i + 5).map(count).reduce((a, b) => a + b, 0);
      if (from < 0 && next > 60) from = i + 1;
    });
  }
  const take = (start: number): { text: string; size: number } => {
    const kept: string[] = [];
    let size = 0;
    for (let i = start; i < paragraphs.length && size < PASSAGE_WORDS; i++) {
      // Stop at the next chapter
      if (size >= LEAST_WORDS && heading(paragraphs[i])) break;
      kept.push(paragraphs[i]);
      size += count(paragraphs[i]);
    }
    return { text: kept.join("\n\n"), size };
  };
  if (from >= 0) {
    const found = take(from);
    if (found.size >= LEAST_WORDS) return found.text;
  }
  // Pick best keyword match
  const keys = new Set(keywords.flatMap(words).filter((w) => w.length > 3));
  const skip = Math.floor(paragraphs.length * 0.03);
  let best = { text: "", score: -1 };
  const step = Math.max(1, Math.floor(paragraphs.length / 300));
  for (let i = skip; i < paragraphs.length; i += step) {
    if (heading(paragraphs[i])) continue;
    const { text, size } = take(i);
    if (size < LEAST_WORDS) continue;
    const seen = new Set(words(text));
    const score = [...keys].filter((k) => seen.has(k)).length;
    if (score > best.score) best = { text, score };
    if (!keys.size) break;
  }
  return best.text;
}

// Wrapped lines joined, _italics_ kept
export const tidy = (text: string): string =>
  text.split("\n\n").map((p) => {
    const lines = p.split("\n").map((line) => line.trim());
    const verse = lines.length > 2 && lines.every((line) => line.length < 56);
    return lines.join(verse ? "  \n" : " ");
  }).join("\n\n").replace(/_([^_\n]+)_/g, "*$1*");

export async function fetchPassage(
  book: Book, section: string, keywords: string[],
): Promise<{ text: string; source: string } | null> {
  for (const source of SOURCES) {
    try {
      const response = await fetch(source(book.id), {
        headers: { "User-Agent": "study-app" },
        signal: AbortSignal.timeout(FETCH_MS),
      });
      if (!response.ok) continue;
      const raw = (await response.text()).slice(0, MAX_CHARS);
      if (!rightBook(raw, book)) {
        console.error(`readings ${book.id} is not ${book.title}`);
        return null;
      }
      const text = tidy(passage(bodyOf(raw), section, keywords));
      return text ? { text, source: `https://www.gutenberg.org/ebooks/${book.id}` } : null;
    } catch (error) {
      console.error(`readings ${book.id}`, error);
    }
  }
  return null;
}

const SURE = /\b(english|literature|language arts|ela|novel|poems?|poetry|short stor(y|ies)|shakespeare|reading comprehension|book report|fiction|literary)\b/i;

export function readsBooks(titles: string, materials: string): boolean {
  if (SURE.test(titles)) return true;
  const named = plainText(titles);
  if (BOOKS.some((b) => b.title.length > 5 && named.includes(plainText(b.title)))) return true;
  return (materials.match(new RegExp(SURE, "gi")) ?? []).length >= 3;
}
