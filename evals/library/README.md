# Do the library's guides help?

`src/zwans/skills/library/` is a shelf of guides. This measures whether a small local model
makes better things with it than without.

- `tasks/`: the jobs, in the order they were written. `website`, `ui` and `resume` were at hand
  while the guides were. Each later one was new to the guide when it was first tried, and
  whatever it showed then went into the guide, so only the newest of each kind say whether a
  guide works for something it wasn't shaped around: `website-4`, `resume-2`, and `ui-7` to
  `ui-9`. From `website-3` and `ui-4` on, another model wrote the briefs.
- `score.py`: fixed checks for each job, with no model judging. The web ones open the page in
  a real browser with the network off, use it, and look at it narrow, dark and with script in
  a text field. They were written before the guides and then left alone, apart from fixes to
  checks that were wrong and two added when a page scored 20 of 24 with its text against the
  window's edge in the browser's default font.
- `run.py`: runs Zwans on each job in an empty folder with an empty home. `with` and `without`
  differ in one setting, `builtin_skills`.
- `links.py`: checks that every link in the guides still answers.

```bash
python evals/library/run.py /tmp/library --models ollama/qwen3.5:4b --repeats 3
```

## What came out (2026-12-22, qwen3.5:4b)

Three attempts each, in scores out of the number of checks.

| New to its guide | With | Without |
|---|---|---|
| `website-4` | 28, 27, 27 of 28 | 21, 20, 22 |
| `resume-2` | 16, 16, 18 of 18 | 14, 16, 12 |
| `ui-7`, `ui-8`, `ui-9`: pages that did their job | 5 of 9 | 7 of 9 |

The website guide works: it brings a layout that is already finished, and a site is mostly
words put into it. The UI guide doesn't, for a model this small. Its pages scored higher, for
dark mode, contrast and labels, and did their job less often: with the loop's checks repaired,
7 of 18 over `ui-4` to `ui-9`, and 12 of 18 without. Copying a page of styles and an example
seems to leave less for working out the logic, and parts of the example stay where they don't belong.
The one job it won, 3 of 3 against 1 of 3, was a to-do list, which its example nearly is. So
Zwans doesn't suggest that guide; it's still there to be asked for.

A score that adds up looks and function hid this. Count the pages that work first.

## What the checks can't tell

They don't say whether the result looks good or reads well. They catch what's
missing or broken. The guides teach some of the same things the checks look for, so read a
gain as "it did what the guide says", not as "it's better in every way". Look at the
screenshots in `shots/` too.
