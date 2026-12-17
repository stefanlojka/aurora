# Plan: the web pages on a phone

**Status: done (2026-12-14).** "Today" below means before step 1. Decided the same day: documents can be approved on a phone, so step 3 is part of the work.

## Goal

A reviewer can do the whole job on a phone: find a document, check the uncertain values against the page, correct them, and approve or reject. Every other page is readable, without the page itself scrolling sideways.

## The problem

The menu always takes 220 px. I measured the 11 views behind the sign-in on 2026-12-14 in the screen tests' browser, with invented data, at 390 × 800 px (a common phone size):

| | Today | Menu hidden, smaller margins |
|---|---|---|
| Width left for the content | **122 px** | 358 px |
| Views wider than the window (of 11) | 9, by up to 305 px | 5, by up to 77 px |
| Width of the document list, and how much of it is visible | 738 px, 120 visible | 738 px, 356 visible |

So hiding the menu helps most, but isn't enough. Three problems remain:

1. **The review page separates the value from its evidence.** The page image ends 727 px from the top, and the first uncertain field in the test begins at 1306 px. They are never on the screen together. On a wide screen the image stays beside the fields and marks the one under the mouse; a phone has neither.
2. **The page image is too small to read.** An A4 page shrunk to 356 px shows 10-point text about 6 px high.
3. **The lists hide what matters.** In the review queue, "Why review?" is outside the visible part. The buttons to confirm, correct and reject a value are 36 px or less, close together, and have only an icon; the explanation appears under a mouse.

The first one is more than inconvenient: **it invites approving a value without looking at the page**, and the human check is the point of the review.

## Recommendation

**One app and one set of pages that adapt to the width.** Below 900 px (the `md` step of the component library) the layout changes; from 900 px up everything stays as it is, except the review page (see step 4).

| Part | Below 900 px |
|---|---|
| Menu | Hidden behind a menu button in the header. It opens over the page and closes after a choice, with Escape, or with a tap beside it |
| Header | The menu button, "AURORA", the role and "sign out". The name and groups move into the menu |
| Document list, search and review queue | The same tables with fewer columns. The file name and status stay, in the queue also the reasons for the review. The rest goes on a small second line under the file name, so nothing is lost |
| Review page | Each field shows **a cut-out of the page** with its value (below) |
| Buttons for a field | Below the value, with words ("Confirm", "Correct", "Reject") and at least 44 px high |
| Other tables (models, administration, history) | Scroll sideways inside their frame, as on a tablet today |

**The cut-out.** AURORA already stores where on the page it found each value, and the page image is already loaded. The field's card shows that part of the image, enlarged to about half the page's width, so 10-point text is about 12 px high, with the value marked and the lines around it visible.

- It shows at once for uncertain fields, and after a tap for the others.
- A tap on the cut-out goes to the whole page image with the value marked. Zooming with two fingers keeps working.
- A field that wasn't found, or a page without an image, has no cut-out. The card says so and offers "Show page".

No change to the API, the database, the permissions or the rules for approving. No new package.

## Risks

| Risk | Handling |
|---|---|
| A cut-out shows too little, and the reviewer approves a value from the wrong place, for example the subtotal | It includes the lines above and below, and the whole page is one tap away. If the value is wider than half the page, the cut-out widens |
| The marked place is itself wrong | As today: the reviewer sees what is written there, next to the value |
| Desktop changes by accident | All changes apply below 900 px only, on the review page below 1200 px. The existing 45 screen tests stay, and run at desktop width |
| A column hidden on a phone holds something needed | It moves to the second line, and a test checks that it's there |
| A phone's browser behaves differently from the test browser | See "Not included" |

## Steps

Each step is its own commit, with tests. After each one the app is complete and usable.

1. **The frame (done 2026-12-14):** the menu, the header, smaller margins, and the five views that are still too wide: the overview's tables, the document page's buttons (which counts for its three tabs) and the audit filter. Also the sign-in page, whose form is always 380 px wide. Test: no view is wider than the window at 360, 390 and 768 px; the menu opens, closes, and shows each role only its own pages.
   - **Tabs that don't fit can be swiped.** They were cut off, so on a phone "History & audit" and "Users & API keys" were only partly visible.
   - **The desktop didn't change:** screenshots of all 11 views at 900, 1024 and 1280 px were identical before and after.
2. **The lists (done 2026-12-14):** documents, search results and the review queue. Test: at 360 px neither list scrolls sideways, and the reasons for the review are visible.
   - **The queue and the search results have one column on a phone:** the reasons and the matching text stand below the file name, where they have the full width.
   - The page controls below a list leave out the words "Rows per page", which screen readers still get.
   - **On a tablet and a small laptop too (2026-12-17):** the review queue and the document list scrolled sideways between 900 and 1199 px, and the queue up to 1535 px (163 px too wide at 1200). Below 1200 px both now use the phone's one-cell rows; from 1200 to 1535 px the queue shows the group and upload time under the file name, and has those columns from 1536 px. A demo test checks both lists at 900 to 1536 px.
3. **The review page (done 2026-12-14):** the cut-out and the buttons. Test: an uncertain field, its cut-out and its buttons fit on the screen together; the cut-out shows the right place, also for a value on page 2 or across two lines; the fields without one say so; the whole review works by touch.
   - **The text in the cut-out is slightly smaller than planned:** 10-point text is about 11 px high at 390 px, because the card has its own margins.
   - The explanation of each review reason is written out, because a phone has no mouse to show it with.
   - From the whole page, a button leads back to the field.
   - **Touching a field no longer changes the page at the top.** It is out of sight on a phone, and loading another page there would move the fields under the finger. For the same reason a field keeps its cut-out and its reasons after the decision.
   - A value that covers more than about a quarter of the page's height is cut off in the cut-out, so that its buttons stay in view. The whole page shows all of it.
   - Each page image is loaded once, however many cut-outs show it.
   - **The desktop didn't change:** the same 36 screenshots as after step 2 were identical.
4. **The review page on a tablet held sideways (done 2026-12-14, added afterwards):** the page image only stands beside the fields from 1200 px up (`lg`). Between 900 and 1199 px it was above them, so a value and its place were rarely in view together. The review page now uses the phone's field cards there too; the menu and the lists keep their wide layout.
   - The cut-out is at most 480 px wide, so the buttons stay close to it.
   - **The whole page is taller than such a screen.** A tap on the cut-out therefore scrolls to the marked value, and the button that leads back stays at the bottom of the screen.
   - It depends on the width only, so a computer's window of that width gets the same cards.
   - Since 2026-12-17 the fields come first and the whole page after them, as each card's cut-out already shows its place.

Step 1 alone already made the app usable for reading. Step 3 was the largest, and the one that makes reviewing on a phone responsible.

## Done when

- All 11 views and the sign-in page pass the width test at 360, 390 and 768 px, in the screen tests that run in CI.
- A test completes a review by touch at 390 px: confirm, correct, approve.
- The pages at 1024 and 1280 px look as before, except the review page at 1024 px (step 4).
- [05](../05-testing-quality.md) and the [to-do list](../todo.md) match.

## Alternatives

- **Only hide the menu.** Little work, but reviewing would look possible on a phone while the evidence is off the screen.
- **Reading only on phones, with reviewing blocked.** Safe and smaller: steps 1 and 2, and a notice instead of step 3. Ruled out, because people should be able to approve on a phone.
- **Keep the page image fixed at the top while the fields scroll.** Simple, but it takes over half the screen, and the text stays too small to read.
- **A separate phone app or separate pages.** Everything would exist twice.

## Not included

- **Reaching AURORA from a phone.** The web port only listens on this computer (`127.0.0.1`), on purpose. Opening it to a network needs a real certificate and a decision of its own ([HTTPS](../operations/runbook.md#https)).
- **A test on a real phone,** because of the point above. The tests use Chromium with a phone's screen size and touch. Safari's engine would be an extra download for the tests.
- **Taking a photo of a document with the phone.** Photos are harder to read than scans, and AURORA has no measurements for them.
- **The Models table on a tablet,** which was a separate point on the to-do list. Done on 2026-12-15: below 1536 px the six metrics share one column, and the stage and dates stand under the version. Since 2026-12-17 each metric has its own column at every width, and below 1536 px the thresholds, gates and buttons also stand under the version. That limit moved to 1680 px the same day: with the wider fonts on Linux the twelve columns were 92 px too wide at 1536 px.
