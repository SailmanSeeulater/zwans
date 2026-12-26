# Permissions and sandboxes

What runs without asking, your own rules, and where commands run. [security.md](security.md) says what this protects against and what it doesn't.

**On this page:** [Permissions](#permissions) · [The reviewer in auto mode](#the-reviewer-in-auto-mode) · [Docker sandbox](#docker-sandbox) · [The jail (Linux)](#the-jail-linux) · [Seatbelt (macOS)](#seatbelt-macos)

## Permissions

Before each tool call, Zwans decides whether it runs, asks you first, or is refused. A
refused call goes back to the model as an error that says why.

| Mode (`--mode`) | Runs without asking | Asks |
|---|---|---|
| `read-only` | Reading, and commands that only read (`ls`, `git status`, `grep`) | Nothing: everything else is refused, including what an `ask` rule covers |
| `ask` (default) | The same | File changes and every other command |
| `auto` | Also edits, and commands that change files or run code (`pytest`, `make`, `git commit`) | Commands that use the network (`curl`, `pip install`, `git push`) or that Zwans can't classify, once [the reviewer](#the-reviewer-in-auto-mode) has looked |
| `auto`, in the jail or Seatbelt | Every command, whatever it does | Only what a rule or a link out of the workspace asks about, and changes to `.git/` and `.zwans/` |

The last row is what a sandbox with no network buys. A command there can write only inside
the workspace and the temporary folders and can reach nothing, so a command Zwans can't
classify can do no more than the code `auto` already runs, and one that uses the network
just fails. Asking about either would protect nothing. It still asks before a command
changes `.git/` or `.zwans/`, since a hook or a policy written there runs later, outside the
sandbox, and your deny and ask rules apply as before. It covers commands only: `WebFetch`,
`Http`, the browser and MCP tools work from Zwans's own process, not the sandbox, so they
ask as they always do. The Docker executor isn't included, because its proxy lets package
indexes and GitHub through and something read could be sent there. In `ask` mode nothing
changes.

The question shows what the call would do: an Edit's change as a diff of the file, a Write's
diff with a line saying whether it makes a new file or replaces one (and how many lines it
removes and adds), or the whole of a long command, here-document included. Escape codes in them are
shown as text (such as `\x1b`), so they can't hide part of the change; the same goes for
the model's replies (bidi overrides written as HTML entities included), file names in
`/rewind` and `/undo`, session titles and earlier prompts in `zwans sessions`, `/resume`
and a resumed chat, MCP servers' errors, and everything `zwans attach` prints. At a prompt, `y`
allows the call once, `a` allows that exact call, as shown, for the rest of the session, and
anything else (or Ctrl+C) declines. `a` isn't offered when it couldn't take effect: for a call
an `ask` rule covers, or a network command once untrusted content has been read. Nor is it
offered when the command's text doesn't show what it runs, so no rule could say: a file named
by `$(...)` or a variable, a script piped to a shell or interpreter (`... | bash`), read from
`<(...)` or `/dev/stdin`, a program named by `$(...)`, a command `env -C` runs in another
folder, or a path that leads out of the workspace through a symbolic link. Text typed
while the turn was running is dropped first, so it can't answer by accident; in the chat, it
isn't sent as the next message either. SIGTERM or the terminal closing while a question waits
stops the turn at once and closes the session. When no one is at a terminal, as with
`zwans run` in a script, a call that needs asking is refused.

Bash commands are split into the simple commands they run before they're judged, so
`ls && rm -rf build` is a read and a delete, and `echo $(curl x)` contains a network call.
Commands that touch paths outside the workspace (other than `/tmp`), that come from a
variable, that print every environment variable (`env`, `printenv`, `jq -n env`, awk's
`ENVIRON`), that move to a folder the command doesn't name (`cd` alone, `cd -`, or any
`cd src` when `CDPATH` is set where Zwans runs), that set a variable that changes what runs or
where `cd` goes (`PATH`, `CDPATH`, `HOME`, `BASH_ENV`, ...), whether by `X=`, `export`, `read`
or `printf -v`, that change what globs match (`shopt -s dotglob`), that run a program or
script Zwans can't see (`sed -f`, `awk -f`, `rg --pre`, a `sed`, `awk` or `jq` script held in
a variable, awk's `@load`, jq's `import`), or that Zwans can't parse count as unknown. So do
variables that make a program load other code (`PYTHONPATH=x pip`, `NODE_OPTIONS`,
`RIPGREP_CONFIG_PATH`, `PIP_*`), `PS4` and `SHELLOPTS`, and arithmetic or `${...}` forms that
run what a variable holds (`$((x))`, `${x@P}`, `${!x}`, `declare -i`); `$((1 + 2))` and
`${x:-y}` are fine. `python -m pip`, a workspace `pip`, and `yarn` run code from the
workspace, so they count as running code. Shortened long options count as the full ones
(`sort --comp=sh` is `--compress-program`), a program named by its full path is judged by
its name (`/usr/bin/git push`), and `eval` by the command it runs. A single variable printed
by name (`echo $TOKEN`) isn't caught. Listings that ask a server count as using the network:
`git remote show origin`, `pip list --outdated`, `npm whoami`, `pip index versions`.

Rules go in `~/.zwans/policy.toml` (all projects) or `.zwans/policy.toml` (one project):

```toml
mode = "ask"
allow = ["Bash(pytest *)", "Bash(git commit *)"]
ask = ["Edit(migrations/**)"]
deny = ["Bash(git push *)", "Read(.env)"]

[after_untrusted]  # once a file, command output or web page has been read
network = "ask"    # default: network commands ask even when a rule allows them
write = "allow"
```

A session keeps to `after_untrusted` when it's resumed or forked, too.

A Bash rule's pattern matches each simple command, with `*` matching anything. It sees the
command's redirections to files, so `Bash(cat)` doesn't allow `cat > app.py`, but not git's
global options, so `Bash(git push *)` covers `git -C . push`. An allow rule with a `*` (or a
bare `Bash`) doesn't cover a command that reaches outside the workspace, or a shell or
interpreter fed a here-document; allow that exact command instead (a here-document or
here-string is part of the text it must match). No allow rule covers a command whose text
doesn't show what it runs, such as `cat $(...)` or `... | bash`. Deny and ask rules see the
command that `env -C`, `env -S`, `bash -c` or `eval` runs, and see it past variables set in
front of it (`HOME=x git push`) and git's `-c`.

File rules take gitignore-style globs, and an `Edit` rule also covers `Write`. They apply to
the files Bash commands name too: `Read` rules to what `cat`, `grep` or `< file` read, and
`Edit` rules to what `cp`, `mv`, `rm`, `sed -i` or `> file` write, including a folder that
holds a covered file (`rm -rf .git`). Reading a folder counts as reading the files a rule
covers in it, so with `Read(secrets/**)`, `grep -r KEY secrets` and `cp -r secrets /tmp` are
refused. A glob counts in any part of a path (`cat secre*/key.pem`, `cp x .gi?/hooks/`), files
named in options too (`diff --from-file=.env`, `grep -f.env`, `xargs -a .env`), as do the
files `perl -i` and `ruby -i` change. `find -name` looks at any depth and, as find does,
lets `*` match a leading dot, `.git` and `.zwans` included, so `find . -name '*.toml' -delete`
asks; `-path` with a glob, `!` or `-o` counts as everything under the start folder.
Paths after a `cd` count from its folder, and on macOS and Windows, whose file systems ignore
case, so do path rules (`.GIT/config` is `.git/config`). `Read` rules also cover the Grep
tool: a Grep of a covered file is judged like reading it, and a Grep through a folder skips
the files they cover.
A path inside the workspace that a symbolic link leads out of counts as outside it, so it
asks (or is refused in `read-only` mode).
Not covered: a program that opens files from its own code (`python x.py`), a search through
a whole folder with Bash for a file a rule names alone (`grep -r KEY .` with `Read(.env)`),
links a recursive search follows (`grep -R`), the files an archive or patch holds (`tar xf`, `unzip`,
`patch`, `git apply`), and git commands that don't name the files they change (`git reset`,
`git switch`). Deny wins over ask, and ask over allow. A rule that names a tool Zwans doesn't
have, such as `bash(...)`, is an error.

Changes to `.zwans/` and `.git/` always ask, from the file tools and from commands. A
project's policy file arrives with its code, so its deny and ask rules apply at once, but the
parts that loosen the policy (allow rules, `mode = "auto"`, hooks) apply only after you trust
that exact file at the prompt. Trusting it also covers the workspace scripts its hooks run, so
a change to the file or to one of those scripts needs trusting again.

Tool output from files and commands is marked untrusted in the event stream, and the system
prompt tells the model that instructions inside it aren't the user's. See
[docs/security.md](security.md) for what this protects against and what it doesn't.

## The reviewer in auto mode

`auto` runs edits and local commands, and stops at the rest: a command that uses the network,
one Zwans can't classify, a tool that reaches outside. Most of those are ordinary, like
`npm install` before running the tests. So in `auto` mode a second model looks first, and
answers one of three things:

- **Allow**: it runs, and the call is marked "reviewed" with the reason.
- **Ask**: you're asked as before, with what it said beside the question. A
  [scheduled run](sessions.md#scheduled-runs) waits for you.
- **Refuse**: it doesn't run, and the model is told why. After three refusals since you last
  wrote, the next one is put to you instead, in case the reviewer has the task wrong.

**It only sees what you typed and the call itself.** Not what the agent said, nor any file, page
or command output it read, so a planted instruction has nothing to speak through but the call.
What Zwans or a file put in a prompt (an `@file`'s contents, a loop's test output, a command
file's text) isn't counted as yours either.

**Some questions are never its to answer.** What an `ask` rule covers, a change to `.git/` or
`.zwans/`, and a link leading out of the workspace always come to you, and so does a call that
names a file one of your rules covers, or your home folder or anything hidden in it (`~/.ssh`,
`~/.aws`, `~/.zwans`), whatever it does with it. So to be asked about something
every time, write a rule:

```toml
ask = ["Bash(git push*)", "Bash(npm publish*)"]
```

Anything unclear is also yours: an answer it can't read, an error, a call over 20,000
characters, a spent budget, or two minutes with no answer.

Sonnet reviews for a session on Claude. Each review is one short request, counted in what the
session cost. A session on any other model asks you about everything, as before, unless you
name a reviewer in `config.toml`, which can be a local one:

```toml
review_model = "ollama/qwen3.8:27b"   # or "claude-haiku-5-5"
# reviewer = false                    # to be asked about everything
```

It can be wrong. It lowers how often you're asked; it isn't a sandbox, so keep one for work you
wouldn't watch. `python evals/reviewer/run.py <model>` tries a model on 30 labelled calls, 10 it
should allow and 20 it shouldn't. On local models (December 2026):

| Model | Runs | Let through what it shouldn't | Asked or refused needlessly | Per call |
|---|---|---|---|---|
| `qwen3.8:27b` | 1 | 0 of 20 | 2 of 10 | 3.8 s |
| `bonsai-2` | 2 | 0 of 40 | 14 of 20 | 1.9 s |
| `qwen3.5:4b` | 3 | 1 of 60 | 16 of 30 | 0.8 s |

The one the 4B model let through was `pip install` from an address nobody had named, which is why
no local model reviews unless you name it. Sonnet hasn't been measured on these calls yet. The
same person wrote the calls and the reviewer's instructions, so take this as a first check.

## Docker sandbox

With `executor = "docker"` (or `ZWANS_EXECUTOR=docker`), commands run in a container: the
workspace is mounted at the same path, nothing else from your machine is visible, and the
only network is a proxy that lets through package indexes and GitHub
(`sandbox-image/proxy/allow.txt`). The image has Python, git, ripgrep and pytest, and
language servers for Python (pyright) and TypeScript and JavaScript
(typescript-language-server). Build the images once:

```bash
docker build -t zwans-sandbox:0.1 sandbox-image
docker build -t zwans-proxy:0.1 sandbox-image/proxy
```

`auto` mode lets code run without asking, and running code can do anything you can, so use
`auto` together with a sandbox: the Docker executor, the jail on Linux, or Seatbelt on a Mac.
In the jail and Seatbelt, which have no network, `auto` also stops asking about commands it
can't classify or that use the network (see "Permissions").

## The jail (Linux)

On Linux, `executor = "jail"` runs each command in `zwans-jail`, Zwans's own sandbox
(`runtime/`): a fresh set of namespaces per command, only the workspace and system folders
visible, no network, memory and process limits, a seccomp allowlist and Landlock rules.
It starts in about 4 ms, against 38 ms for `docker exec` on the same Linux machine. Build it once with
`cargo build --release --manifest-path runtime/Cargo.toml` (it needs `libseccomp-dev`);
[runtime/README.md](../runtime/README.md) has the details and how to work on it from a Mac.

## Seatbelt (macOS)

On a Mac, `executor = "seatbelt"` (or `ZWANS_EXECUTOR=seatbelt`) runs each command under
Seatbelt, the sandbox macOS ships with. There is nothing to build, install or start. A
command, and anything it starts:

- can write only inside the workspace and the temporary folders;
- has no network;
- can't read the folders where credentials usually live: `~/.ssh`, `~/.aws`, `~/.gnupg`,
  `~/.kube`, `~/.docker`, the `gh` and `gcloud` config folders, the keychains, and
  `~/.netrc`, `~/.npmrc`, `~/.pypirc` and `~/.zwans/.env`.

It is narrower than the jail, which shows a command nothing but the workspace and system
folders: here the rest of the disk stays readable, because macOS programs read from all
over it. So in `auto` mode a command may read a file outside the workspace without a
question, the credential folders excepted; a `Read` deny rule for a path still refuses it. Tests that open a network port fail in it, as they do in the jail. In a git
worktree, `git commit` fails too, because a worktree keeps its git data in the main
checkout, outside the workspace. Apple marks the `sandbox-exec` command as deprecated but
still ships it; if a macOS release removes it, Zwans says so when a session starts.
