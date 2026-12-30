# Web UI and desktop app

**On this page:** [Web UI](#web-ui) · [Desktop app](#desktop-app) · [Screenshots](#screenshots)

## Web UI

`zwans serve` starts a server on this machine, for the browser and for `zwans attach`:

```bash
cd web && npm ci && npm run build && cd ..    # once, and after the UI changes
zwans serve                                   # prints a link: open it
zwans attach                                  # a new session, from the terminal
zwans attach 20261102-2049                    # join one that's open in the browser
```

The home screen is an empty session. The box to type in sits at the foot, exactly where a
session's box is, so nothing moves when the session starts. Type the task and press Return
to start (Shift+Return adds a line); the permission mode is a switch inside the box. Above
the box are two chips, each opening a tray upward: the folder (the latest you worked in is
already picked; the tray lists the others, and *Another folder* takes a path or opens a
folder dialog in the desktop app) and the model. The middle of the page holds a few ways to
begin: the demo, carrying on with the latest session, *Just chat*, a failed eval attempt to
read, and what's wrong when no model can be reached.

The window is three columns that meet at a line, with nothing floating between them: the
sidebar, the conversation with its header bar on top and the input box docked at the
bottom, and the side pane. Only the sessions in the sidebar scroll; its top and its foot
stay put. The button at the window's top left hides the sidebar, and so does ⌘B (Ctrl+B). A
window tiled to half a laptop's screen (720px or more) still shows the sidebar beside the
conversation; the side pane opens over the conversation there, and in a narrower window the
sidebar opens over the page too. In the desktop app the window's buttons sit in a strip at the
top of the sidebar, which also drags the window. They don't zoom with the page (⌘+ and ⌘−), so
the room left for them follows the zoom, and they stay centred in the strip.

The link carries a token after `#`, which the browser keeps; every API call and WebSocket
needs it, and the server listens on 127.0.0.1 only. The server also leaves its address and
token in `~/.zwans/server.json`, readable only by you, for `zwans attach`. Each start makes a
new token, so after restarting the server open the new link; a page still holding the old
one says so. A session that was open when the server stopped is resumed when you open it.

- **Sessions:** start one in a folder, or resume a saved one. Text streams in as the model
  writes it; each tool call is a card with its input and result, and Edit and Write show a
  diff. When the policy asks, the question appears above the input box with Allow once,
  Always allow (only when it would take effect, as in the terminal) and Deny, and an Edit or
  Write shows the diff it would make. A Task call lists what its subagent did.
  Below the input box, *Read-only · Ask · Auto* changes the mode the next calls are judged
  by, in a session or a chat; the policy's rules still apply, and a session resumed later
  starts in its policy's mode again. `/compact` summarizes the older messages now, as the
  terminal's does. `/btw <question>` asks a side question, while a turn runs too: the answer
  shows above the message box until you put it away, and isn't part of the session. Scrolling up while the model writes stays where you put it, with *New
  below* to jump back; reaching the end follows the text again.
  Hovering over a session in the sidebar shows a ⋯ button, which opens its actions. *Pin* keeps
  it at the top. *Rename* names it (so does double-clicking it), and an empty name goes back to
  its first prompt. *Delete* deletes it after you press Delete again: its conversation, transcript and
  kept tool output go, and the files it changed stay. The *Find a session* box searches every
  saved session by its title, folder or model, and so does the ⌘K palette.
- **Diagrams:** a ` ```mermaid ` block in a reply is drawn as its diagram (flowcharts,
  sequence, class, state and ER diagrams, timelines, Gantt and pie charts), with *Source* to
  see the text, and in the dark themes' colors when one is on. A diagram still being written
  shows as text until it settles; one that doesn't parse stays text, with why. The model's
  text can be steered by what it read, so a diagram is drawn at Mermaid's strict level and
  shown as a picture: nothing in it can run a script, follow a link or load anything, and
  directives inside it (`%%{init}%%`, front matter `config:`) are taken out. Mermaid loads
  the first time a diagram is shown.
- **While it works:** a line under the conversation says what it's doing: *Reading*
  `src/app.py`, *Running the tests*, *Writing*, *Thinking* or *Waiting for you*, with the
  time so far and the tokens written this turn. The browser tab's title and the session's dot
  in the sidebar show the same. The model's thinking is folded to its latest line, *Thought*,
  and opens with a click (or always shows, from Settings).
- **Steering:** what you send while a turn runs doesn't stop it. Enter, or the *Steer* button
  beside *Stop*, queues it above the input box, "at the next step"; the model reads it after
  its current tool calls, or before it would finish, and carries on with it in mind. It shows
  in the conversation where it arrived. Esc or *Stop* stops the turn instead. A steer still
  unread when a turn stops starts the next one. Images and files wait for the turn to end. `zwans
  attach` steers the same way; the local terminal holds what you type until the turn ends.
- **Copy, retry and fork:** your prompts and each finished reply have a copy button (a reply
  copies its text, without thinking or tool calls). The last turn has *Retry*, which undoes it
  and sends its prompt again; it needs checkpoints, so a chat doesn't have it. Each finished
  turn has a fork button, which opens a new session with the conversation up to that turn
  (see [Forks](sessions.md#forks)).
- **When a turn fails:** the error has the way on from it. If the model never answered (Ollama
  isn't running, say), *Try again* sends the same prompt, with its attachments; the model
  sees it once however often you press it. If tools had already run, *Keep going* carries on
  from what they did, and *Start over* undoes the turn and sends its prompt again.
- **Keyboard:** ⌘K (Ctrl+K) searches sessions, views and commands from any page; Enter sends,
  Shift+Enter adds a line; Esc stops the turn; `/` goes to the message box; `J` jumps to the
  latest message; ⌘B (Ctrl+B) shows or hides the sidebar and `⌘\` (`Ctrl+\`) the side pane (in the
  terminal, Ctrl+B is the shell's); `?` lists these. Tab completes a slash command.
- **Changes:** the side pane's *Changes* tab, with a count of files, lists every file the
  session changed since it started, commands' edits included, marked added, changed or
  deleted with their `+`/`−` counts; click one for its diff. Files you changed between turns
  say so. Below, *Put back to before a turn*
  undoes any turn, listing the files first, and *Ship* commits the files you tick on a branch and
  opens a pull request (see [Shipping a session's work](sessions.md#shipping-a-sessions-work)).
- **Chat:** choose *Just chat* on the home screen, or *New chat* in the command palette, to
  talk to the model with no project folder. A chat has no tools for files or commands, so
  the model can't read your files or run anything on your machine. With `web = true` it can
  still use the web: Claude's own search and fetch, or `WebFetch` and `WebSearch` with
  another model. On a Mac it also has `Python`, in a sandbox with no files and no network.
  It follows your own `~/.zwans/ZWANS.md`, and it is saved, listed, resumed
  (from the terminal too, with `zwans --resume`) and billed like any session. Hooks, MCP
  servers, skills and undo don't apply to it.
- **Files:** paste, drop (anywhere on the conversation) or attach (the paperclip) any file
  to send with a message. Each shows as a chip with its name, kind and size, and an × to
  take it off before sending; the sent message keeps the chips. How a file reaches the model
  depends on what it is, told by its bytes where they say:
  - PNG, JPEG, GIF and WebP images go as images, up to 5 a message and 3.75 MB each.
  - Text and code, CSV, JSON and the like up to 100 KB go inside the message.
  - Everything else, up to 100 MB and 10 files a message, is saved in the session's folder
    under `.zwans/attachments/` (a `.gitignore` there keeps it out of git and out of what
    *Ship* commits) and named in the message by its path, with the tool that opens it: Read
    for a PDF (page by page) or a long text file, Data for a spreadsheet or Parquet file,
    Video for a video, Archive for a zip or tarball, and a command for the rest: `whisper`
    for a recording, `textutil` or `pandoc` for a Word or PowerPoint file.
  - A chat has no tools, so there a PDF's text is read by the server and sent inside the
    message, and a file only a tool could open is refused with the reason.

  A file too big, or one too many, is refused with a message saying so.
- **Pictures in replies:** a Markdown image in a reply shows in the conversation. One in the
  session's folder (`![chart](../out/chart.png)`) is fetched from it; one embedded as a `data:`
  PNG, JPEG, GIF or WebP shows as it is; one on the web waits for you to click *Show*, since
  loading it tells that server it was seen and a reply steered by a planted instruction could
  put anything in its address. Pictures a tool returns (a screenshot, a scanned PDF page, a
  video's frames) show under its call while the conversation still holds them.
- **Undo:** hover over one of your messages and choose Undo to take back what that turn and
  every later one did to the files, using the checkpoints, and drop them. Before undoing, it
  lists the files it would remove or restore, as they are now. Files only you changed stay;
  ones you changed after the agent are listed apart, and the button says you'd lose that. Afterwards the prompt is back in
  the box, to edit and send again. Its attachments aren't kept, so attach them again to resend it.
  A *Redo* bar then brings it back, until the next turn (see [Undo and redo](sessions.md#undo-and-redo)).
- **One session, many clients:** every browser tab and `zwans attach` on the same session
  sees the whole conversation and every new event, and any of them can send the next task
  or answer a question. `zwans attach` asks the same way the chat does, with the same preview. Ctrl+C in `zwans attach` interrupts the turn; with nothing running,
  it detaches and the session keeps going in the server.
- **Evals:** every run in `evals/reports/` with a pass-rate chart per suite, each run's
  attempts and transcripts (a failed attempt's shows what its check printed), and `compare`
  with its confidence intervals. Pick a task to see
  two attempts' transcripts side by side, lined up step by step, with the first step where
  they differ marked: that's where a regression starts.
- **Leaderboard:** for each set of tasks, everything that was run on it (agent, model,
  effort, executor and config, with repeat runs pooled), ranked by pass rate and then by
  cost per attempt, over a chart of the two. Each row has a 95% range for its pass rate and
  says whether a task-by-task comparison can tell it from the top row, so a few lucky
  attempts don't read as a win. Runs with `--agent claude-code` or `--agent codex` land on
  the same board as Zwans's.
- **At a glance:** a session's header has a thin meter for how full the context is, up to
  where older turns get summarized; it turns amber near that point and opens the context
  inspector. Once a session has a few tool calls, a strip down its right edge has one mark per
  call, by turn: faint for reading, the accent colour for an edit, grey for a command, green
  or red for tests that passed or failed (by RunTests, or a test command's exit code).
  Hovering a mark names the call, and clicking it jumps to its card. Edit cards show the lines
  added and removed, `+12 −3`, with five blocks in proportion.
- **Usage:** tokens and cost across every session and chat: tiles for today, this week,
  this month, this year and all time, a chart by day, week, month or year in tokens or
  dollars, how the tokens divide (input, cache writes, cache reads, output), and totals by
  model. It's read from the sessions' transcripts, in this machine's timezone; a deleted
  session's usage is kept in `~/.zwans/usage-archive.jsonl`, so the totals don't drop. Costs
  use today's prices: a model on this machine costs nothing, and a hosted one the config
  gives no `prices` for adds tokens and no cost. Eval runs and rooms aren't counted.
  *The past year, day by day* shades each day of the last 53 weeks by its tokens or cost,
  with your active days and streaks; hover a day for its tokens, cost and sessions.
- **Side pane:** beside the conversation, with tabs: *Under the hood*, *Changes*, *Activity*
  and, for a session on a folder, *Terminal*; `+` opens a page in another, such as the
  project's dev server (`localhost:3000`), to watch it while Zwans works on it. Drag the
  pane's edge to resize it (double-click resets it, and the arrow keys move it when it has
  focus); the button at its top right hides it. Its width and tabs are remembered. In a
  browser, a site that refuses to show inside another page stays blank, with a link to open
  it in your browser; in the desktop app a page tab is a real browser tab that shows any
  site, with back, forward and reload, in a session of its own with no access to Zwans (a
  link that opens a new window, or a download, goes to your browser, and only when you
  clicked it).
- **Activity:** where the session runs: the folder and its git branch, what commands run on
  (this Mac, or a sandbox, and whether it has the network), the model, the mode, the MCP
  servers (and why one didn't start, with *Sign in* for one that needs it) and the tools. Under it, the output of the agent's
  commands as they print, and of its background jobs, with a *Stop* button for each job
  still running; the tab's badge counts them. Stopping a job doesn't start a turn: the model
  is told at its next one that you stopped it.
- **Terminal:** your own shell (your login shell, as you), in the session's folder, outside
  any sandbox. It stays while the session is open, so leaving the tab or reloading the page
  comes back to it with its scrollback; *Restart* gives a fresh one, and closing the session
  stops it. Terminals are on when the server listens only on this machine; `zwans serve
  --terminal` turns them on beyond it (anyone with the token gets a shell) and
  `--no-terminal` off. There are none on Windows.
- **Commands for you:** when there's something only you can do in a shell, Zwans gives the
  command on a line of its own, with *Copy* and, in a session with a terminal, *Terminal*,
  which puts it at your prompt. It never presses Return: a command in a reply is the model's
  words, and running it is up to you. It won't type one with characters you can't see, or
  into a program that's running, or where bash may be in vi's command mode. Empty and stuck screens show the command they need the same
  way.
- **While it works:** the mark by the working line is a Z with a light running along it, and
  how it moves says what kind of work it is: reading goes back and forth, writing draws the
  letter, a command marches. Where the context was
  compacted there's a line of ticks: they stand for the context as it was, and those still
  standing are the share that was kept, to scale. It opens to the summary. *Motion* in
  Settings turns all movement off, as your system's reduced motion setting does.
  When a command prints a local address (`http://localhost:5173`, say), a strip above the
  input box offers *Preview*: it opens the page in a tab that reloads itself 0.7 s after Zwans
  changes a file. *Reload when files change* turns that on or off for any tab, up to 8 tabs.
- **Notifications:** with your permission, the browser tells you when a turn finishes or when
  Zwans needs your answer, while its window isn't the one you're looking at; clicking one
  opens the session. Each kind can be turned off in Settings, and a soft chime turned on.
- **Titles:** after the first turn, a session names itself in two to six words, from its
  first prompt and the start of the reply, asked of Haiku for a Claude session and of the
  session's own model otherwise (`title_model` picks another; `titles = false` turns it off).
  Until then, or if it fails, the title is the start of the first prompt. A name you give it
  always wins.
- **Settings:** theme, accent colour, text size, density, conversation width, motion, whether
  thinking shows folded, notifications, and the mode and model new sessions start with. They
  are kept in this browser, and each change shows at once in a preview at the top.
- **Themes:** nineteen, from the menu at the foot of the sidebar or the command palette.
  Twelve are light: Paper, five on a white page that differ in their accent (Chalk, Lagoon,
  Orchid, Ember, Fern) and six on a tinted one (Sand, Mint, Lilac, Sky, Blush, Citrus). Seven
  are dark: Graphite, Blue Slate, Mustard Charcoal, Midnight, Pine, Plum and Espresso. "Match
  system" follows the system's light and dark mode with Paper and Graphite. The page fades
  from one to the next. A test checks every theme's text against what it sits on, so each one
  can be read.

While working on the UI, `zwans serve --dev-origin http://localhost:3000` lets `npm run dev`
(with `NEXT_PUBLIC_ZWANS_API=http://localhost:8765`) call the API.

## Desktop app

`desktop/` puts Zwans in its own window (macOS, Electron). It runs the Zwans installed from
this checkout, from this folder, so it uses the same `.env` and `~/.zwans/config.toml`.

```bash
cd desktop && npm install
npm run app    # build the web UI and open the app
npm run pack   # or build desktop/dist/Zwans-darwin-arm64/Zwans.app
```

`Zwans.app` can go in Applications or the Dock, but it keeps pointing at this checkout: after
changing the web UI, `npm --prefix web run build` is enough; after moving the repo or changing
`desktop/`, run `npm run pack` again. The window opens at the size and place you left it, and
tiles to exactly half the screen.
The app's icon and the browser tab's come from the logo in `brand/`; after changing the logo,
run `node desktop/make-icon.cjs` and copy `brand/favicon.ico`, `brand/zwans-icon-dark.svg`
and `brand/png/apple-touch-icon-180.png` over `favicon.ico`, `icon.svg` and `apple-icon.png`
in `web/src/app/`.
The side pane's page tabs are real browser tabs here (see *Side pane* above).
Closing it stops its sessions, which you can resume from the sidebar. Commands run directly on the Mac unless you set
`executor = "seatbelt"`, so without it stay in `ask` mode unless you trust the task.

## Screenshots

These come from the built-in demo, which replays a scripted model: nothing is sent to a
model and nothing is charged, but the tools really run, in a copy of a small project.

The home screen:

![The home screen: watch the demo, just chat, or pick a folder and describe the task](screenshots/landing.png)

Before a change, Zwans asks, and shows the diff it would make:

![Zwans asking before an edit, with the diff it would make](screenshots/approval.png)

The Activity tab: where the session runs, and the output of each command it ran:

![The Activity tab: the session's environment and its commands' output](screenshots/activity.png)

Nineteen themes, seven of them dark. This is Graphite:

![The same session in the Graphite dark theme](screenshots/dark.png)

And six more:

![The same session in Midnight, Pine, Plum, Espresso, Citrus and Blush](screenshots/themes.png)
