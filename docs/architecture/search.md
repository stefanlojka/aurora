# Plan: a search that finds what people mean

**Status: done (2026-12-14).** "Today" below means before the change.

## Goal

Someone who types a word, a name or a number finds the documents that contain it, also in another word form, without its accents, or as part of a longer number. What they type doesn't end up in a log.

## The problem

The search covers the recognised text of each page, and a word must match exactly. I tested it on 2026-12-14 in a temporary database with 20,000 synthetic documents (20,622 pages):

| Typed | Finds today | Why |
|---|---|---|
| `invoices` | 2,024 pages, while `invoice` finds 6,803 | Each form is a word of its own |
| `faktura` | not "fakturan" or "fakturor" | The same |
| `wikstrom` | 0 of 650 pages with "Wikström" | `ö` and `o` are different letters. The OCR itself reads some capital `Ö` as `O`, and then the right spelling misses the page |
| `255468` | 0 pages, although an invoice has the number `INV/2023/255468` | The number counts as one word |
| `SE9068113405079547758191` | 0 pages, although the same IBAN is there with spaces | With spaces it is six words |

Two more gaps follow from the code:

- **A value a reviewer corrected can't be found.** The search reads the page's text, where the misread value still stands.
- **File names aren't searched.**

**And a privacy problem:** the search text is part of the address (`/documents/search?q=...`), and nginx writes every address into its log, after an error also into its error log. I confirmed it with an invented name. Someone who looks for a patient leaves the patient's name in a log that isn't covered by the access groups. The API's request log leaves the search text out.

## Recommendation

Three parts. PostgreSQL stays the only search engine, and the access check stays inside the same query.

### 1. Keep the search text out of the logs

The app sends the search as `POST /documents/search` with the text in the body, which nginx doesn't log. The `GET` version is removed: only the web app uses it, and integration clients aren't allowed to search. nginx also stops logging the part of an address after the `?`, for anything added later.

**Found while building it:** when the database refuses a search, for example because it takes too long, the API logged the error together with the search text. The same could happen to page texts and field values, in the workers too. Database errors are now logged without such values.

**Error messages:** nginx always writes the full address into its own error messages, so no address may hold free text. Two others did: the file-name filter `GET /documents?q=`, which the web app didn't use and step 3 replaced, and the reason for a deletion, which is now sent in the body too (2026-12-14).

### 2. Word forms and accents

- **Accents are ignored** on both sides, with PostgreSQL's own `unaccent` extension.
- **A typed word also matches the beginning of words.** It is shortened to its stem first, in English and in Swedish: `invoices` becomes `invoic…` and finds invoice, invoices and invoiced; `faktura` becomes `faktur…` and finds fakturan and fakturor. A stem that ends in `i` also stands for `y` (`parties` finds party).
- **Exact matches come first.** Otherwise pages with "certificate" push those with the typed "certificates" off the first page: of the first 25 results, 0 were exact without this rule and 25 with it.
- **Unchanged:** typed words under four letters, numbers, text in quotation marks and excluded words (`-word`) must match exactly, apart from accents.

I compared it with the usual solution, which indexes every page with an English and a Swedish dictionary as well:

| | Today | Three dictionaries | Recommended |
|---|---|---|---|
| Word pairs that should match (31) | 0 | 17 | 26 |
| Word pairs that shouldn't (21) | 0 | 7 | 13 |
| Typical time for a search, `invoice` / `parties` | 63 / 3 ms | not measured | 34 / 14 ms |
| Index for 20,622 pages | 6.6 MB | not measured | 6.3 MB |

The last column was measured with the finished code, whose query also joins the documents. The first attempt took 17 and 3 ms without that.

**It finds more, and more that is wrong:** `party` also finds "partial", and `contract` finds "contractor". I wrote both lists myself and chose difficult words for the second, so the numbers compare the solutions, but don't say how often this happens. I accept the wrong matches because they come after the exact ones, while a document that isn't found at all goes unnoticed.

### 3. Numbers, corrected values and file names

The search also looks in the extracted fields and the file names:

- The typed text counts as one piece, without spaces and accents, from four characters on. It may stand anywhere in the value, so `255468` finds `INV/2023/255468`, and an IBAN is found with or without spaces.
- A field's reviewed value counts if there is one, otherwise the predicted one. Rejected values and earlier runs don't count.
- These results come first and say where the match is, for example "iban" or "file name". A page is listed once, and a file name's match is shown with the document's pages if those match too.

There is no index for this yet. In the first attempt, which didn't ignore accents, the fields alone took 28 ms, and under 1 ms with an index. With the finished code a whole search takes 93 to 149 ms (15 searches, 20,622 pages, 97,718 fields). An index is worth adding when the collection is much larger.

## Risks

| Risk | Handling |
|---|---|
| A search shows something from another group's document | The access check stays part of the query, for fields and file names too. Each new source gets its own test with a user of another group |
| Too many results | Exact matches first; quotation marks search exactly |
| Typed text breaks the query | PostgreSQL parses the text first, as today, and only its words are changed. Tests with quotes, brackets and operators |
| The migration changes a large table | It rebuilds one column: 1 s for 20,622 pages. `document_pages` can't be used meanwhile |
| A backup can't be restored, because the search settings are part of the database now | Tried with a dump into an empty database: it works. CI's restore test covers it afterwards |
| A service account lacks a right for the new settings | The OCR worker writes pages with its own restricted account; its integration tests run against the migrated database |

## Steps

Each step is its own commit, with tests and documents.

1. **The logs** (done). Small and independent. Test: after a search, neither nginx log contains the text.
2. **Word forms and accents** (done). A migration, the query, the highlighted words. Tests: the word lists of this plan, Swedish and English; quotation marks, `or` and `-word`; exact matches first; paging without gaps or repeats.
3. **Fields and file names** (done). Tests: part of a number, an IBAN with and without spaces, a corrected value, a rejected one, another group's document, characters such as `%` and `_`. In the app, each result says where the match is.

## Done when

- Every example in the first table finds its document (done).
- The search text is in no log (done).
- [ADR 0003](../adr/0003-postgresql-and-object-storage.md), the [API overview](../api/README.md), the [threat model](../security/threat-model.md) and the [to-do list](../todo.md) match (done).

## Known limits

- **Some Swedish forms stay separate.** `fakturan` doesn't find "faktura", `avtalet` doesn't find "avtal", and `ansökan` and `ansökningar` don't find each other. Typing the shorter form helps for the first two.
- **Short words have no other forms:** `taxes` finds "tax", but `tax` doesn't find "taxes".
- **The Swedish part is tested with single words only.** All of AURORA's documents are in English, with some Swedish names.
- **All words must be on the same page,** as today. In values and file names, the whole typed text must stand together: `Nordvik 255468` doesn't combine a name and a number from two fields.
- **Values are found as AURORA stores them:** a date as `2026-12-14`, an amount as `4822.50`. As written on the page, they are found in its text.
- **Misread words** are only found if the beginning is right: "invoicc" is, "lnvoice" isn't.

## Alternatives

- **Three dictionaries** (compared above). It misses "fakturan" and "avtalet" even for the base form, and stores every word up to three times.
- **Recognise each page's language** and use one dictionary. Documents mix languages, for example English text with Swedish names, and a wrong guess hides a page.
- **Similar spelling** (`pg_trgm`) for the page text. It would find misread words, but long pages are similar to many things. Worth a second look if misread names turn out to be a problem.
- **Elasticsearch or OpenSearch.** Better language support, but a further service that would need its own copy of the access rules ([ADR 0003](../adr/0003-postgresql-and-object-storage.md)).
- **Search by meaning.** A stretch goal in the [requirements](../01-product-requirements.md), and a separate project. It wouldn't help with numbers and names.
