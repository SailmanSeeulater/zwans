# Seven drafts for a new look

Seven pictures of how Zwans could look, to pick one from. Each is a static HTML page at
1600×1000 (open it in a browser) and a PNG made from it. None of them is wired to anything.

![All seven drafts side by side](overview.png)

They all show the same session, so they can be compared: *Invoices with a discount come out a
little high*, in `~/code/invoices` with `claude-opus-5-5` in Ask mode. You attach a screenshot
of the invoice and the pricing rules as a PDF; Zwans thinks, reads `invoice.py`, runs the tests
(one fails), edits two lines, runs them again (all pass) and answers. The inspector shows the
same numbers in every draft: 17,420 tokens in context (system prompt 1.3k, tool definitions
11k, messages 3.2k, tool results 1.9k), five model calls, $0.095, 81% from the cache.

## What every draft does

- **No gaps.** Today the sidebar, header, conversation, composer and side pane are separate
  glass cards with 10px between them and around the window (`.shell`, `.session` and
  `.session-main` in `web/src/app/globals.css` each set `gap: 10px`, and `.shell` adds
  `padding: 10px`). In every draft the panes meet edge to edge, divided by a 1px line or by a
  change of colour, and nothing floats over a background.
- **Room for the window's buttons.** Each draft keeps the traffic lights in a strip of their
  own (a title bar, or the top of the sidebar), with nothing under them. Today the sidebar's
  top padding is meant to do this, but *New session* still sits under the buttons.
- **The same parts:** New session, Commands (⌘K), Find a session, Open and Recent sessions,
  and Rooms, Races, Evals, Usage and Settings; a header with the title, mode, model picker,
  context meter, Share and Inspect; the conversation with an image and a PDF on your message,
  a folded *Thought*, tool calls with the edit's diff and the failing test, and a Markdown
  reply; a composer with an attach button for any file, *Read-only · Ask · Auto* and Send;
  and the inspector with what's in context, the model calls, cost and cache hit rate.

## 01 Studio, after the Claude apps

![Draft 01](01-claude.png)

A calm, warm room for long sessions. Warm greys instead of blue-greys, replies set in a
serif (Iowan Old Style) and everything else in the system sans, and tool calls kept quiet:
a thin timeline of one-line steps with a coloured dot for each result, and only the edit
opened to its diff. The composer is a docked strip with an orange send button.

- **Taken from the Claude apps:** the warm dark neutrals and a clay accent, serif replies,
  your message as a soft bubble with file cards above it, *Thought for 6s* folded to one
  line, a sidebar that is a full-height column with the window's buttons at its top.
- **What it would change in the web UI:** drop `.glass` and the wallpaper for flat surfaces;
  a serif for `Markdown` replies; tool cards in `Conversation.tsx` become timeline rows
  (open on click), with the edit's diff open by default; the inspector's totals move to a
  footer that lines up with the composer.

## 02 Terminal, after OpenCode

![Draft 02](02-opencode.png)

Zwans as a full-screen terminal app, in the browser and the desktop app alike: one
monospace grid (Menlo), panes split by single lines, a prompt box, and a status line with the
keys. Good for people who live in `zwans attach` and want the web UI to feel the same.

- **Taken from OpenCode:** the near-black background with a peach accent, messages marked by
  a thick coloured bar on the left (blue for you, peach for Zwans), tool calls as plain
  lines with ✓ and ✗, the failing test's output inline, a bordered prompt with
  `>`, and a bottom status line with mode, model, context and cost.
- **What it would change in the web UI:** a new theme plus a "terminal" density that sets
  everything in the mono font and turns cards into lines; attachments become text tags
  (`[image]`, `[pdf]`); the inspector draws its bars with block characters; every pane shows
  its key in its header. The most work of the three "after" drafts, and the least like
  today.

## 03 Editor, after Zed

![Draft 03](03-zed.png)

Zwans as an editor's agent panel: dense, every pixel on a grid of 1px lines. Open sessions
are tabs, the sidebar is a project tree with groups that fold, the inspector is a dock along
the bottom (context, a table of model calls, cost and cache side by side), and a status bar
runs along the foot of the window.

- **Taken from Zed:** the One Dark-like palette with a blue accent, a title bar holding the
  project, branch and model, tabs with a coloured top edge for the active one, tool calls as
  bordered cards with a header row and a status icon, diffs with a coloured gutter bar and
  syntax colours, context pills for attachments, and a status bar.
- **What it would change in the web UI:** the side pane (`SidePane.tsx`) moves to the bottom
  and can still be dragged to resize; *Open* sessions become tabs above the conversation;
  the header's parts move into the title bar and tab bar; a status bar is added;
  `UnderTheHood.tsx` lays its sections out in three columns and the model calls as a table.

## 04 Ledger

![Draft 04](04-ledger.png)

The session read as a ledger. Each step is one ruled line with its time on the left and,
in the right margin, the model call that made it: its number, time, tokens in, cached and
out, and what it cost. The inspector's totals become a masthead under the header (context
with its breakdown, cost, cache hit rate, calls, changes), so the whole inspector is visible
without opening anything.

- **Inspiration:** account books and annotated manuscripts; set in Charter with small
  capitals for labels and the Zwans orange as the only colour.
- **What it would change in the web UI:** the conversation becomes a three-column grid
  (time, content, margin), and the per-call rows in `UnderTheHood.tsx` move into the margin
  beside the step they produced; the side pane is no longer needed for the inspector, so it
  is free for previews and Changes; a cost per call is shown (today only the total is).

## 05 Instruments

![Draft 05](05-instruments.png)

A cockpit for watching an agent work. An omnibox across the top searches sessions and runs
commands; an icon rail switches between Sessions, Rooms, Races, Evals, Usage and Settings;
tool calls form a run log with status lights and a time bar each, and the edit shows its
diff before and after side by side. The inspector is drawn as instruments: a ring for the
context, a waterfall of the model calls over the turn's 4.1 seconds, a cost bar per call,
a cache gauge, the files the turn touched and the `/budget`.

- **Inspiration:** flight and monitoring dashboards; navy with cyan, lime, amber and violet,
  set in Avenir Next.
- **What it would change in the web UI:** the sidebar splits into a rail and a sessions
  list; ⌘K becomes a visible box in a top bar; a turn's tool calls group into one run log;
  a side-by-side diff option in `DiffBody.tsx`; the mode toggle becomes a sliding switch; the
  inspector gains the waterfall and a list of files touched, built from the events it has.

## 06 Talk and Work

![Draft 06](06-talk-work.png)

The conversation and the work, side by side. The left column is only the talk: your message,
the thought, one short line per tool call and the reply. Clicking a line opens what it did on
the stage to the right: the whole file with the edit marked, the test run before and after
the edit, the attached image or PDF, or a live preview. The inspector is a strip along the
bottom that is always visible.

- **Inspiration:** a review tool next to a chat; neutral greys with a violet accent.
- **What it would change in the web UI:** the side pane becomes the main stage and gets the
  tool results (diff, tests, files, previews) as tabs, with *Step 3 of 4* to move between
  steps and *Put back* on an edit; tool cards in the conversation shrink to one line each;
  a test view that compares two runs; `UnderTheHood.tsx` gets a one-line form for the strip.

## 07 Signal

![Draft 07](07-signal.png)

Swiss poster rules with the Zwans colours. The sidebar is the Zwans orange from the logo,
the working area is black, the inspector is paper, and everything is square and set in
Helvetica Neue on a strict grid. Each event has a number down the left; your prompt is set
large like a headline; tool calls are rows of a table; deleted lines are struck through; and
the header's bottom edge is the context meter, an orange line 9% of the way across.

- **Inspiration:** Swiss and International Style posters, and the Zwans logo itself. The only
  draft with a light pane in a dark theme, which is part of the idea: the numbers sit on
  paper.
- **What it would change in the web UI:** a new theme with no radius and heavier rules;
  the header's border doubles as the context meter; tool calls render as a table in
  `Conversation.tsx`; numbers in the inspector get much larger.

## Making the pictures again

The PNGs were made with Playwright's Chromium at 1600×1000 and a scale of 1. The pages use
fonts that come with macOS (Iowan Old Style, Charter, Avenir Next, Helvetica Neue, Menlo and
the system font), so they look as drawn on a Mac and fall back to other fonts elsewhere.

```python
from pathlib import Path
from playwright.sync_api import sync_playwright

with sync_playwright() as p:
    page = p.chromium.launch().new_page(viewport={"width": 1600, "height": 1000})
    for html in sorted(Path("docs/design").glob("0*.html")):
        page.goto(html.resolve().as_uri())
        page.screenshot(path=str(html.with_suffix(".png")))
```

## Ten drafts for the landing page

`landing/index.html` holds ten drafts of the page you land on (`web/src/app/page.tsx`), in one
file you can open in a browser. Unlike the seven above they respond: the folds open, the
choices change what the page says, and Start only tells you what it would do. Keys: 1 to 0 or
the arrows pick a draft, A shows all ten, H narrows the window to half a laptop's screen, T
switches between the Graphite and Paper themes.

Every draft follows the same three rules, taken from [impeccable](https://github.com/pbakaus/impeccable)'s
notes on stripping a design down:

- **One thing to do:** type the task and start. Nothing else is the size of that.
- **Everything else is one line that opens in place:** the folder, the permissions, the
  model, the demo and the missing-key warning each show their current value and a chevron,
  and unfold where they are. No menus over the page, no cards.
- **No prose until you ask for it:** the paragraph about the demo and the three lines about
  the API key are behind their folds. The key warning is four words until opened.

| | Draft | After | The idea |
|---|---|---|---|
| 01 | Hearth | Claude | One composer; folder, permissions and model are chips inside it |
| 02 | Prompt | OpenCode | A terminal's page: a prompt, a status line you can click, folded lines |
| 03 | Pills | DeepSeek | Toggles inside the box; folders and the demo are one tap each under it |
| 04 | Sentence | a form that reads as prose | The settings are a sentence whose underlined words open |
| 05 | Rows | a settings pane | A prompt, then one-line rows that open under themselves |
| 06 | Bar | a command bar | Type and press Return; the other things it can do are listed with keys |
| 07 | Resume | Zed's welcome page | Your folders first, one line each; a task starts in the one picked |
| 08 | Docked | an empty session | The box is where it stays once you start; its tray opens upward |
| 09 | Doors | a choice of two | Folder and chat side by side; the unused one folds to a strip |
| 10 | Line | a blank page | No box: one large line to type on and a shelf at the foot |

The app's home screen is built from draft 08, Docked.
