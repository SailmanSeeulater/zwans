# Tools

What the model can use, beyond reading, editing and running commands.

**On this page:** [Web search and fetch](#web-search-and-fetch) · [Pictures from the web](#pictures-from-the-web) · [Generated pictures](#generated-pictures) · [GIFs and short videos](#gifs-and-short-videos) · [Several edits at once](#several-edits-at-once) · [Linters and type checkers](#linters-and-type-checkers) · [Language servers](#language-servers) · [Running the tests](#running-the-tests) · [Finding your way around](#finding-your-way-around) · [A Python session](#a-python-session) · [Watching a video](#watching-a-video) · [PDFs and notebooks](#pdfs-and-notebooks) · [Calendars](#calendars) · [Packages](#packages) · [Your own server: Http](#your-own-server-http) · [Databases](#databases) · [Long logs](#long-logs) · [Speed and coverage](#speed-and-coverage) · [Using a page: Browser](#using-a-page-browser) · [Data files and images](#data-files-and-images) · [Understanding a codebase](#understanding-a-codebase) · [Finding what broke, and timing](#finding-what-broke-and-timing) · [This machine, and CI](#this-machine-and-ci) · [Study: learning a topic first](#study-learning-a-topic-first) · [Fewer tools](#fewer-tools)

## Web search and fetch

The model can search the web (`web_search`) and read a page (`web_fetch`), for a library's
documentation or an error message. The Claude API runs both on Anthropic's servers, so:

- they work with every executor, and the jail or Docker doesn't keep them off the network;
- the policy can't stop a single search or fetch, though what they bring in counts as
  untrusted, so later changes are checked as after untrusted content;
- a search costs $0.01 on top of tokens, which the cost shown includes; a fetch costs only
  the tokens of the page, at most 25,000.

Each search and fetch shows as it happens, like a tool call, between the text written before
and after it. When an answer cites pages it found, Zwans lists them under it as Sources.

Set `web = false` to turn them off.

Other models have no web tools of their provider's, so Zwans gives them two of its own, which
run on this machine:

- `WebFetch` reads a page and returns it as Markdown. It keeps the page's content, its
  `<main>` or `<article>`, and leaves out menus, banners, footers and hidden elements, which
  on a typical docs page is a quarter to two thirds less to read. Code blocks come through
  exactly as written, fenced with their language, and tables as Markdown tables. A PDF comes
  back as its text, page by page. A file on GitHub is fetched as the raw file, and an issue
  or pull request through GitHub's API, as its description and comments without the page
  around them. A page drawn by its JavaScript, which has little in its HTML, says so and
  points to the Browser tool.

  How much comes back at once follows the model's context window: up to 60,000 characters,
  or a quarter of the window when the provider says how big it is (about 24,000 characters
  for a local model with 32k tokens). A longer page is cut at a paragraph break and says
  which `offset` to fetch it again with for the rest. Given a `question` as well, a model
  reads the page and only its answer comes back: a few hundred tokens instead of the page's
  thousands. That model is `subagent_model` when you set one, so a cheap one can do the
  reading for an expensive one. A page too long for it is read in parts, up to four, and the
  answers combined.

  A server that times out or answers 429, 502, 503 or 504 is asked twice more, waiting as
  long as its `Retry-After` says, up to ten seconds. A page fetched in the last ten minutes is
  read from memory, so reading on with `offset` or asking another question about it doesn't
  fetch it again. It only reaches public addresses, and each redirect is checked too. The
  connection goes to the address that was checked, so a name that answers with a public
  address and then a private one (DNS rebinding) is refused. For a server on this machine,
  the model uses `curl` through Bash.
- `WebSearch` is offered once the config says where to search: Brave's API, with its key in
  `BRAVE_API_KEY`, or a SearXNG server you run.

  ```toml
  [web_search]
  provider = "brave"        # or "searxng", with url = "http://localhost:8888"
  ```

  A SearXNG server that isn't running fails every search, and the error says so: nothing is
  answering at its address. In Docker, `docker start searxng` brings it back; a container
  you stopped yourself stays off when Docker restarts.

Unlike Claude's, these go through the policy, judged like a command that uses the network:
they ask first, in `auto` mode too, and are refused in `read-only` mode and wherever a
network command would be after untrusted content. Their rules name hosts, as
`WebFetch(docs.python.org)`, `WebFetch(*.python.org)` or `WebFetch` for every host. A chat
gets them too. With a Claude model and `web = true`, Claude's own are used and these are left
out.

## Pictures from the web

Ask to see something, as "show me a picture of xQc" or "what does a grey heron look like",
and the model calls `ImageSearch`: it asks the search service under `[web_search]` for
pictures, downloads the first that can be had, and shows them in the chat, up to four in one
call. When it doesn't know who or what you mean, it searches the web first and then searches
pictures by the exact name.

- The web UI and the desktop app show the pictures under the call, each listed with the page
  it's on. The terminal can't draw them, so there you get their addresses.
- A model that reads images sees the pictures too, and can say what's in them. One that
  doesn't, as most small local models, is told that pictures came with the result and that
  you see them: the first time its server refuses a request for holding a picture, Zwans
  sends it again without, and leaves pictures out for that model from then on.
- Search services list pictures that can't be fetched: the host refuses programs, the link is
  dead, or the format is one a model's API doesn't take (AVIF, SVG). So three are tried for
  each one wanted, each by its own address and then by the search service's thumbnail of it.
- Pictures are fetched only from public addresses, as `WebFetch` fetches pages, and can be at
  most 3.75 MB each.

It's offered whenever `[web_search]` is set, to Claude models too, whose own web search finds
pages and not pictures. The policy judges it by the search service's host, so it asks first;
to stop it asking, allow that host: `ImageSearch(localhost)` for a SearXNG server on this
machine, `ImageSearch(api.search.brave.com)` for Brave. What it brings in counts as
untrusted, as a page does.

A search can return a picture of the wrong person or thing, and the pictures belong to
whoever published them: the page each came from is listed so you can check both.

## Generated pictures

Ask for a picture that doesn't exist yet, as "generate an image of a lighthouse at dusk", and
the model calls `GenerateImage`. Zwans draws nothing itself and neither does any model it
talks to (Claude writes and reads; it doesn't draw), so the tool runs an image generator you
have installed and name in the config:

```toml
[image_generation]
command = [
  "mflux-generate-z-image-turbo",
  "--model", "filipstrand/Z-Image-Turbo-mflux-4bit",
  "--prompt", "{prompt}",
  "--width", "{width}", "--height", "{height}",
  "--seed", "{seed}", "--steps", "9",
  "--output", "{output}",
]
timeout = 600     # seconds one picture may take
```

That one is [mflux](https://github.com/mflux-community/mflux), which runs image models on
Apple silicon: `uv tool install mflux` installs it, and the first picture downloads the
model, 6 GB for Z-Image Turbo at 4 bits, so make one yourself in a terminal before asking
Zwans for one. Any program does that takes a prompt and writes a PNG, JPEG or WebP file where
`{output}` says; `{prompt}` and `{output}` are required, and the size and seed are passed
where you put them. Ollama isn't one: it generated images as an experiment early in 2026 and
has since taken that out.

- The picture shows under the call in the web UI and the desktop app, and a model that reads
  images sees it, so it can look at what it made and try again. A model that doesn't read
  them is told a picture was made and that you see it. The terminal names the file.
- It's kept in `pictures` under Zwans's home (`~/.zwans/pictures`), named for the time, the
  prompt's first words and the seed. Nothing in the workspace changes, so the tool is allowed
  in every mode and never asks; ask for the picture to be copied into the project and that
  copy is judged like any other change.
- The model chooses the size, 1024x1024 unless it has a reason, up to 1.6 million pixels: a
  bigger PNG can't be sent to a model's API. The result gives the seed, and the same seed with
  a changed prompt keeps most of the composition.
- The program is run as it's written in the config, with no shell, so a prompt is always one
  argument and can't add a command or a flag. A project's `.env` can't set it.
- It runs on this machine as you, outside the jail or container a session's commands run in:
  it needs the GPU and the downloaded model. One picture is made at a time.

On a 32 GB M5, Z-Image Turbo at 4 bits takes about 100 seconds for a 1280x720 picture, most of
it the nine steps, and about 8 GB of memory while it runs. The model is loaded again for
each picture.

## GIFs and short videos

`MakeVideo` makes a GIF or an MP4 and plays it under the call, with a button to save it:

- **From pictures:** files in the project, or ones `GenerateImage` made. A *slideshow* holds
  each with a slow zoom and fades into the next; an *animation* shows each as a frame. Up to 60.
- **From a video:** part of it, as a GIF or a shorter MP4, which keeps its sound.

"Make a GIF of a lighthouse at dawn, noon and night" is three pictures and then one of these.
It moves pictures you have; it doesn't generate motion, as a video model does. A GIF can be 30
seconds and an MP4 three minutes; the MP4 is sharper and about a tenth of the size.

It needs `ffmpeg`, as `Video` does, and is left out with it by `video = false`. ffmpeg runs where
commands do, in the sandbox if there is one, on copies in a scratch folder that goes when the
call ends. A `Read` rule covers the files it reads. What it makes is kept with the generated
pictures in `~/.zwans/pictures`, not in the project, so it's allowed in every mode, and it still
shows when you open the session again.

## Several edits at once

`MultiEdit` makes several exact replacements in one call, in one file or across files, so a
change that touches five places costs one model call instead of five. Either all of them are
made or none: if one doesn't fit, nothing is written and the error says which. The policy
judges each file as an `Edit` of it, so rules written for `Edit` cover it. Set
`multi_edit = false` to turn it off.

## Linters and type checkers

`Diagnostics` runs the project's own checkers in one call and reports what they find. It
finds them from the project's files, in the root and the folders just inside it: ruff, mypy,
pyright, tsc, eslint, `cargo check` and `go vet`. Given paths, it runs only the checkers for
those files. A checker that isn't installed is named and skipped.

The policy judges a call by the commands it would run, exactly as if Bash ran them: it asks
in `ask` mode, runs in `auto`, and a rule such as `Bash(mypy *)` covers it. To run your own
commands instead of the ones found, list them; `false` turns the tool off.

```toml
diagnostics = ["make lint", "make typecheck"]
```

It only knows what the checkers know. ruff with its default rules won't notice a function
that was deleted from another file, so it complements the tests and doesn't replace them.

## Language servers

After each edit, Zwans asks the file's language server what is now wrong with it and adds
the errors the edit brought to its result, so the model sees a misspelled name or a wrong
argument straight away, not later when the tests fail. Errors on the lines the edit changed
come first, then the rest of the new ones, up to ten:

```
Replaced 2 occurrences in src/app.py.

pyright now reports 2 errors in src/app.py:
On lines this edit changed:
  42:12 "totl" is not defined [reportUndefinedVariable]
Elsewhere in the file:
  88:9 "compute_total" is not defined [reportUndefinedVariable]
Not shown: 3 errors the file already had.
```

Only errors are reported, not warnings, and only new ones: errors the file had before the
change are counted, not listed, so a file that was never clean doesn't repeat its old
errors after every edit. An error counts as the same one if its code, its message and the
text of its line are the same, wherever the line has moved. The text from before comes from
the server, if it had the file open, or is read just before the edit or command (for a
shell command, from a copy of the workspace's source files kept up to date before each
one, up to 20 MB). A file with no new errors adds nothing, and a server that doesn't answer
within a few seconds is skipped. Each file type uses the first of these
servers that is installed (on `PATH`, or in Zwans's own environment):

| Files | Server | Install |
|---|---|---|
| Python | basedpyright, pyright, or `ruff server` (lint errors only) | `pip install pyright` |
| TypeScript, JavaScript | typescript-language-server | `npm i -g typescript typescript-language-server` |
| Go | gopls | `go install golang.org/x/tools/gopls@latest` |
| Rust | rust-analyzer | `rustup component add rust-analyzer` |
| C, C++ | clangd | with LLVM |

Files changed by a `Bash` command or in the `Python` session are checked too, since models
often edit with scripts (`sed -i`, a heredoc, a Python script over many files). Zwans notes
the time and size of the workspace's source files before the command runs and checks the
ones that changed after, up to ten, in path order. With no diff to go by, each file's new
errors are listed without the "lines this edit changed" split. Folders whose names start
with a dot, and `node_modules`, `__pycache__`, `venv`, `env`, `target`, `dist` and `build`,
aren't looked in; a workspace with more than 10,000 source files isn't watched.

A server starts the first time it's needed and keeps running until the session ends. It is
a program like any other, so starting one goes through the policy: Zwans judges its command
(`pyright-langserver --stdio`) as if Bash ran it. In `ask` mode you're asked once per
server per session; the question shows as a `LanguageServer` call marked *by Zwans*. In
`auto` mode it starts without asking, an allow rule such as
`Bash(pyright-langserver *)` stops the question, and in `read-only` mode (or plan mode) it
doesn't start. A no lasts for the session. When nobody can answer, as with `zwans run`
in `ask` mode, the server isn't started and nothing is said.

Servers start through the session's executor, so they run in its sandbox, where they can
read only what the sandbox shows them:

- **Seatbelt** runs the servers installed on your machine, as the local executor does.
- **Docker** runs the servers installed in the image. `sandbox-image/Dockerfile` installs
  pyright and typescript-language-server (with the tsserver beside it); gopls and
  rust-analyzer aren't there, since each needs its whole toolchain. When the session starts,
  Zwans asks the container, in one `docker exec`, which servers it has, so the table above
  is read against the container, not your machine. Rebuild the image to get them.
- **The jail** runs the servers on your `PATH`, as it does every other tool: the folders on
  `PATH`, and the environment around each `bin` folder, are visible read-only. A server
  whose command is a link to somewhere else (an npm global install linked into `~/bin`,
  say) has the folder holding its `node_modules` shown too. A server is talked to over its
  input, which the jail now passes on after its spec line (`"stdin": true`), so rebuild the
  jail (`cargo build --release --manifest-path runtime/Cargo.toml`) to get them.

The workspace has the same path inside Docker and the jail as outside, so the file paths a
server is told and answers with need no change. Every path still goes through one map
between the two (`PathMap` in `lsp/client.py`), for a sandbox that mounts the workspace
somewhere else.

Some servers run code from the project unless told not to. The built-in setups turn that
off: rust-analyzer runs without build scripts, proc macros or `cargo check` on save;
typescript-language-server uses the tsserver installed next to it, not the project's
`node_modules/typescript`, and doesn't download type packages; gopls runs with
`GOTOOLCHAIN=local` and `GOPROXY=off`, so it downloads neither a Go toolchain nor modules.
(OpenCode 1 started its servers with neither a question nor these settings; OpenCode 2
dropped language servers.)

The `Lsp` tool puts questions to the same servers: where a name is defined, every place
that same thing is used, its type and documentation (`hover`), what a file defines, matching
definitions across the project, and a file's errors now. The model gives the line and the
name as written on it, rather than a column, since models count columns badly.

`Rename` with `line` renames by meaning through the same server: the model names the file,
the line and the name on it, and the server's own rename (`textDocument/rename`, after
`prepareRename` when the server has it) says every edit in every file. Two different things
with the same name stay apart. The edits go through the same steps as an `Edit`:

- The server is asked before the call is judged, so the policy judges exactly the files its
  edits change, each as an `Edit` of it, and the question shows their diff. A rule that
  refuses one of them refuses the whole rename. The server is started first if it isn't
  running, judged as its command as above.
- Nothing is written unless every edit can be made as the server meant it: a file outside
  the workspace, edits made against an older version of a file than the one the server was
  sent, edits that overlap, or a file created or deleted refuse the whole rename. A file the
  server moves (rust-analyzer renames a module's file with the module) is moved, when the
  new path is in the workspace and free.
- A file that changes between the server's answer and the writing (while you're asked, say)
  stops the rename, and nothing is written.
- Files are written through the executor as `Edit` writes them, so checkpoints can undo the
  turn and the diff shows in the terminal and the web UI. The model hears which files
  changed and how many edits each had:

```
Renamed Store to Shop by meaning, through pyright: 4 edits in 2 files: report.py (3), shop.py (1).
```

A server that can't rename says so, and the model can leave out `line` to rename by name.

Add a server, or change or turn off a built-in one, by name. `lsp = false` turns all of
this off:

```toml
[lsp_servers.pyright]
command = ["pyright-langserver", "--stdio"]
settings = { python = { analysis = { typeCheckingMode = "strict" } } }

[lsp_servers.lua]
command = ["lua-language-server"]
extensions = [".lua"]
roots = [".luarc.json"]

[lsp_servers.clangd]
disabled = true
```

A server runs in the nearest folder above the file that holds one of its `roots` files
(`go.mod`, `tsconfig.json`, `pyproject.toml`, ...), or in the workspace. `initialization`
replaces a built-in server's initialization options, which turns the safety settings above
back on, so set it only for servers you trust with the project's code.

## Running the tests

`RunTests` finds the project's test runner the same way (pytest, a `package.json` test
script, `cargo test`, `go test`), runs it, and returns one line when everything passes or
the failures when it doesn't. `paths` and `filter` narrow it. The policy judges it by the
commands it would run, as it does `Diagnostics`. To run your own commands instead:

```toml
test_commands = ["make test"]
```

## Finding your way around

- `Outline` lists what a file defines, or every source file in a folder: functions, classes
  and types with their line numbers, without the bodies. Python is read with its own
  parser, so signatures are exact; other languages are matched line by line.
- `References` lists every place a name is used.
- `Rename` changes a name everywhere it is used, in one call, and reports a diff of every
  file. The policy judges each file as an `Edit` of it. With `line`, it goes by meaning
  through the language server instead (see "Language servers").

`References` and `Rename` (without `line`) go by the name, not by meaning: they have no
language server behind them, so two different things with the same name are treated as one (the `Lsp`
tool, under "Language servers", goes by meaning). In Python a
name inside a string or a comment is left alone; in other languages a whole-word match is
used, which can't tell.

- `ShowChanges` is everything the session has changed, as one diff, read from the
  checkpoints. It includes what commands changed, and works outside a git repository.
- `Docs` returns the signature and documentation of an installed Python module, class or
  function, from the project's own Python, so the model doesn't guess at a library.

## A Python session

`Python` runs code in an interpreter that keeps its variables between calls, as a notebook
does. It is started by the session's executor, so it is sandboxed whenever commands are, and
the policy judges a call as `python -c` with that code. With the Docker executor it runs
in the container, and with the jail in a jail of its own (rebuild the jail for it). A chat
gets it on a Mac, in a Seatbelt sandbox of its own with an
empty folder and no network, where it runs without asking.

## Watching a video

Models take in text and pictures, not video, and a frame a second of a ten-minute video
would be about a million tokens. `Video` gives the model what it needs for a fraction of
that:

- **Frames:** 9 by default (up to 16), spread evenly over the video and tiled into one
  image of about 1,700 tokens, with each frame's time.
- **The transcript:** what's said, with times. It comes from a subtitle file beside the
  video (`talk.srt` or `talk.vtt` for `talk.mp4`), or a subtitle track inside it. Failing
  those, Whisper transcribes the sound when it's installed (`pip install openai-whisper`),
  which takes a while on a long video.

For a closer look at a moment, the model calls it again with `start` and `end` around it, so
the same number of frames covers seconds instead of minutes. Ten minutes with a transcript
comes to about 5,000–8,000 tokens.

`Video` is offered when `ffmpeg` is installed (`brew install ffmpeg` on a Mac). ffmpeg runs
where commands do, in the sandbox if there is one, and its pictures go to a scratch folder
in the workspace that is removed when the call ends. A `Read` rule covers it, so
`deny = ["Read(private/**)"]` keeps the model from watching videos there too. Set
`video = false` to leave it out.

## PDFs and notebooks

`Read` takes a PDF as its text, page by page: the first 20, or the ones `pages` asks for, as
`"21-40"`. A page with almost no text, as a scan is, comes with its pictures attached for the
model to look at. A Jupyter notebook comes as numbered cells with their outputs, text cut
short and plots attached, instead of the JSON. `NotebookEdit` changes one cell by that number
or its id: replace its source, insert a cell, or delete one. Changing a code cell clears its
outputs, which no longer match. It's a file change, so the policy treats it like `Edit`.

`PDF` goes the other way: Markdown or HTML made into a PDF, for a report, a handout or notes
to send. The model gives the text, or a `.md` or `.html` file, and Chromium lays it out and
prints it: Markdown gets a plain print style with tables, code blocks and images (by paths
relative to the file), HTML with its own `<style>` sets its own look. A4 or Letter, portrait
or landscape, with page numbers. Scripts in the page don't run, and nothing loads from the
web or from outside the workspace. It needs Playwright, as `Browser` does
(`pip install 'zwans[browser]'` and `playwright install chromium`), and is left out
without it. Writing the PDF is judged like `Write`, and reading its source like `Read`.

## Calendars

`Calendar` writes events to an `.ics` file, which Apple Calendar, Google Calendar and Outlook
open to add them: a release plan, an on-call rota, a study schedule. Each event has a title
and a start (a date alone for an all-day one), and can have an end or a duration, a place,
notes, reminders, and a repeat (`daily`, `weekdays`, `weekly`, `fortnightly`, `monthly`,
`yearly`, or an RRULE such as `FREQ=MONTHLY;BYDAY=1MO`) until a date or a number of times.
An event with a `cron` expression becomes that schedule's next runs. Given a `timezone`, the
file carries the zone's rules, so the events land at the right time anywhere, across
daylight saving changes; without one, times float, the same clock time wherever the calendar
is. `Read` shows an `.ics` file as its events, soonest first, rather than its raw lines.

## Packages

`Packages` asks PyPI, npm or crates.io about a package instead of trusting what the model
remembers: the latest version and recent ones with their dates, what it needs (Python, Node
or Rust version), its links, the latest release notes from GitHub when the project is there,
and known vulnerabilities in a version from [OSV.dev](https://osv.dev). The policy judges a
call as a request to the registry's host, so `allow = ["Packages(pypi.org)"]` lets it look
up Python packages without asking; the package's name also goes to OSV.dev and GitHub.

## Your own server: Http

`Http` sends a request to a server on this machine or the local network, such as the API
you're building while it runs: any method, headers, and a JSON or plain body. The reply
comes back as its status, the headers that matter and the body, with JSON laid out. It
reaches only local addresses (`WebFetch` reaches only public ones), and the policy judges a
call by its host: `allow = ["Http(localhost)"]` stops it asking.

## Databases

`Database` looks at a project's data. With no query it lists the tables and their columns;
with one, it returns the rows as a table, at most 200. A SQLite file is given by path and
opened read-only. For Postgres, the address stays in an environment variable,
`DATABASE_URL` unless the call names another, so the password never passes through the
conversation; `psql` runs the query alone in a read-only transaction. It reads only, so it
runs without asking; to change data the model uses `sqlite3` or `psql` through Bash, which
the policy judges like any command. A `Read` rule covers a SQLite file.

## Long logs

`Logs` reads a log too long to read line by line. Lines that differ only in times,
numbers, ids, addresses or quoted values are grouped, so fifty thousand lines become a few
dozen kinds, each with its count and where it first and last came. Errors and warnings come
first, and a Python traceback stays whole under its exception. A `pattern` narrows it.

## Speed and coverage

`Profile` runs a Python script or module under cProfile and lists the functions that took
the most time, by their own time and including what they called, so "make it faster"
starts from measurements. `RunTests` with `coverage` runs pytest under coverage.py and lists
the files with lines the tests never ran, least covered first, with the line numbers. It
needs coverage installed in the project (`pip install coverage`); without it the tests run
plain, and the result says so.

## Using a page: Browser

`Browser` opens a page in headless Chromium, usually the app you're building, and gives the
model an outline of it rather than a picture: headings, text, links, buttons and fields, each
it can act on marked with a ref such as `[e7]`. It clicks, types, picks options and presses
keys by ref, and every action returns the page as it is afterwards, with the console errors
and failed requests since the last one. A screenshot is there for when the look matters; the
outline costs a fraction of it. The page stays open between calls until the session ends.
`audit` checks the open page for common accessibility problems (missing alt text, unnamed
buttons and links, unlabeled fields, low contrast, skipped heading levels, duplicate ids)
and reports how fast it loaded: time to first byte, the largest paint, layout shift, and the
requests and the largest of them. It's a script run in the page; nothing is downloaded.
The policy judges each call by the page's host, so `allow = ["Browser(localhost)"]` lets it
work on a dev server without asking.

It needs Playwright, which isn't installed with Zwans:

```bash
uv tool install --reinstall '.[browser]'
~/.local/share/uv/tools/zwans/bin/python -m playwright install chromium
```

(Or, in a development environment, `pip install -e '.[browser]'` and
`playwright install chromium`.) Set `browser = false` to leave it out.

## Data files and images

`Data` summarizes a data file instead of reading it: CSV or TSV, JSON Lines, a JSON array of
records, an Excel workbook or a Parquet file. It gives the row and column counts, then for
each column its type, how many values are empty and how many distinct, the range and mean
of numbers and dates, and the most common values of a column with few of them, followed by
the first rows as a table. With `group_by` set to a column, it also gives each of that
column's values its row count and the sum and mean of every number column (or of those named
in `columns`), the 40 biggest groups first: the average price per region without writing a
script. Excel is read without an Excel library; Parquet is read by a
small script run with the project's own Python, which needs pyarrow, pandas or duckdb. For a
file over 100 MB only the start is read, and the summary says so.

`Chart` draws numbers as a chart under the call in the web UI, as an [MCP App](extending.md#mcp-apps)
view built into Zwans: bars, lines, areas (stacked or not) or a scatter, from rows the model
passes or from a CSV, JSON or JSON Lines file. It picks bars for names and a line for numbers
or dates, lays bars sideways when their labels are long, and turns long data (one row per
name and value) into one series per name. The view follows the theme, shows the values under
the pointer or the arrow keys, and switches to a table of the numbers. The model gets a text
summary instead: each series' range, where its high and low fall, its last value and its
shape in block characters, and a warning when series differ too much in size to share an
axis. Limits keep a chart readable (8 series, 3 for a scatter, 60 bars), and a `Read` rule
covers the file. The terminal shows the summary.

`ImageDiff` compares two images, such as screenshots before and after a CSS change, and says
what changed: the share of pixels that differ, the changed areas as rectangles, and a
picture of the after image dimmed with the changed areas outlined in red. It decodes PNG
itself and uses ffmpeg for JPEG and WebP. The threshold sets how much a color must change to
count, so anti-aliasing noise is ignored. A `Read` rule covers both images.

`Read` lists what's in a zip or tar archive, and `Archive` extracts one, or the members
matching `only`. It refuses paths that would land outside the folder, skips links and
devices, stops at 10,000 files or 1 GB, and doesn't overwrite files unless told to. The
policy judges it as writing to the folder it extracts into.

## Understanding a codebase

`History` explains why code is the way it is, from git. Give it a file and a line range and
it shows who last changed each run of those lines and in which commit, then how the range
changed over its last commits, each with its full message, since that is where the reason
is usually written, and a pull request link when the subject names one. Give it just a file
to see its last commits and what each changed.

`Imports` maps a Python or JavaScript/TypeScript project's imports: circular imports, modules
nothing imports (possibly unused), and the most imported ones. Given a module, it says what
it imports and what imports it. TypeScript path aliases from `tsconfig.json` are followed.

`OpenAPI` reads an API's OpenAPI or Swagger spec, from a file or a server on this machine
(as FastAPI's `/openapi.json`), and lists its endpoints by tag. Asked about one endpoint, it
gives the parameters, request body and responses with their schemas written out as compact
shapes, `$ref`s resolved.

`Cron` explains a cron expression in words and lists its next run times, in the local time
zone or one you name. GitHub Actions schedules run in UTC.

## Finding what broke, and timing

`Bisect` finds the commit that broke something. Give it a commit where things worked and a
shell command that exits 0 when they're fine and non-zero when they're broken, and `git
bisect` runs it on the commits in between until one is left. You get that commit with its
message and what it changed, what the test printed there, and each step of the search. It
needs a clean working tree and always ends with `git bisect reset`, so the branch comes back
as it was; with uncommitted changes, `use_worktree` searches in a temporary copy instead.
The policy judges the test command as if Bash ran it.

`Benchmark` measures how long a command takes, reliably: several runs after a warmup, with
the median, mean, range and spread, and a warning when the runs vary too much to trust.
`against` compares two commands, run in turns so drift affects both, and a Mann-Whitney
test says whether the difference is beyond noise. Benchmarking the same command again later
in the session compares it with the last result, so before and after a change needs nothing
more.

## This machine, and CI

`Env` lists the environment variables a project expects and which of them are set, by name
only: values are never read out. Names come from `.env.example` and similar files, the code
(Python, JavaScript and TypeScript, Rust, Go, Ruby, pydantic settings classes) and Compose
files. For each it says where it's read, whether the environment commands run in sets it,
whether `.env` defines it, and whether the code has a default; missing ones come first. It
warns when `.env` is tracked by git, and doesn't open a `.env` the policy hides.

`Ports` shows which processes listen on which TCP ports: localhost only or all interfaces,
the process, how long it has run, its command line and folder, with this project's first.
It never stops anything; that's a `kill` through Bash, judged like any command.

`Containers` looks at Docker (or Podman) containers without changing anything: every
container with its image, status, health, ports and Compose service, or one container's
state, restarts, exit code, out-of-memory kills, health checks and the end of its logs.
Environment variables are listed by name only.

`CI` explains why a GitHub Actions run failed: the failed jobs and steps, and the end of each
failed step's log, where the error usually is, with timestamps and the runner's noise
removed. With no arguments it takes the current branch's latest failed run. It needs `gh`
installed and logged in, and the policy judges it as a request to `github.com`.

`Audit` checks every pinned dependency in the project's lockfiles (uv, poetry, pip
requirements, Pipfile, npm, yarn, pnpm, Cargo, Go, Bundler) against
[OSV.dev](https://osv.dev)'s known vulnerabilities, in a few batched requests, and lists
the vulnerable ones, most severe first, with the version that fixes each. The policy judges
it as a request to `api.osv.dev`.

`Notify` shows a desktop notification, for when you asked to be told that something is done
or a long task finishes. The text goes to the system as arguments, never into a script.

Ports, Containers, CI and Notify run their program (`lsof`, `docker`, `gh`, `osascript`)
outside the sandbox, which can't reach the network or the Docker daemon, and are offered only
when that program is installed.

## Study: learning a topic first

Some tasks rest on something the model doesn't really know: a library newer than its
training, a niche format, a field with its own words. Models rarely say so; they write what
looks right. With `Study`, Zwans does what a person would. It writes down what it would need
to know, searches, reads, searches again with the words it has learned, looks at how
repositories do it, tries it, and says it back in its own words.

The model starts one by itself when it meets something it couldn't explain, and
`/study <topic>` asks for one:

```
/study how CRDTs merge text
```

What a prompt could only ask for, Zwans checks:

- **A source has to have been opened.** Zwans watches the session's own calls, so a finding
  that cites a page nobody fetched is refused. Search results don't count. Each page comes
  back with a number to cite it by, and a reminder to note what it said.
- **Finishing has a bar:** every question answered or named as unknown, three sources from
  at least two places, a repository read (or a reason why not), and something tried, which
  means a program really ran. After
  two refusals the next finish is taken, and says what it lacks, so a small model can't get
  stuck.
- **It survives compaction.** When the context is compacted, the study goes back in word for
  word after the summary, as an active `/goal` does, rather than being summarized by a model.
  It's saved with the session as well.

A finished study can be kept as a guide in `~/.zwans/learned/<topic>.md`: the explanation,
how to use it, what goes wrong, what was tried, each finding with its source, and what's
still unsure. The model asks before keeping one, showing you the guide; in the web UI, *Keep
for later* does it. Later sessions are told which topics there are guides on, and load one
with `Study`. Since a guide is made from pages strangers wrote, only its topic goes in the
system prompt, and what's loaded counts as untrusted, as a web page does. Delete a guide's
file to forget it.

This doesn't train the model: what grows is what Zwans has written down. The reasoning is in
[docs/design/study.md](design/study.md).

`GitHub` is the tool that reads repositories: `search` finds them by topic, with their stars
and when they were last pushed to; `repo` shows one's README and files; `read` gives a file.
It never sends a token, even when the environment has one, so it only sees what's public.
GitHub allows that 10 searches a minute and 60 other requests an hour; reading a file
doesn't count.

Both need the web tools (`web = true`), and a project: a chat doesn't have them. Their
requests go through the policy like WebFetch's. `study = false` turns both off.

## Fewer tools

Every tool's definition goes with every request: with every tool on, about 11,000 tokens,
most of them for tools a given task never calls. A small model also chooses worse the more
it has to choose from. So a session starts with only the everyday tools (reading, writing
and editing files, searching, Bash, RunTests, TodoWrite, Task, Skill, AskUser and the web)
plus `ToolSearch`, whose description lists the rest by name and what they do. The model
loads one by calling `ToolSearch` with its name, and then it stays loaded for the rest of
the conversation. That roughly halves the first request: on `ollama/qwen3-coder:30b`, from
9,794 input tokens to 5,125.

How a tool loads depends on the model:

- Claude gets every definition in every request, the ones not loaded yet marked
  `defer_loading`, and the API loads one when `ToolSearch`'s result names it. The front of
  the request never changes, so the prompt cache holds.
- Other models get only the tools loaded so far, and a loaded tool joins them from the next
  request. A local server reads the conversation again once when that happens.

A model that calls a listed tool without loading it first (qwen3-coder often does) gets it
run anyway. Keep a tool loaded from the start, or turn this off:

```toml
always_tools = ["Python", "ShowChanges"]
tools_on_demand = false
```

Leave tools out altogether by name:

```toml
disabled_tools = ["Python", "Memory", "Docs"]
```
