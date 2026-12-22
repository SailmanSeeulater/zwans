# Study: learning a topic before working on it

**The problem.** A task can rest on something the model doesn't really know: a library newer
than its training, a niche format, a field with its own words. Models rarely say so. They
write something that looks right. A person would notice, look it up, follow what they find,
read how others did it, try it, and only then start.

**What it isn't.** Nothing here trains the model. Its weights don't change. What improves is
what Zwans *has*: a written understanding, with its sources, that later work starts from.

## How a person learns, and what does it here

| A person | Zwans |
|---|---|
| Admits what they don't know, as questions | `Study start`: the topic, why it's needed, 1 to 8 questions |
| Searches, learns the field's own words, searches again with those | WebSearch, or Claude's own search; `Study ask` adds the questions that come up |
| Reads pages, not just the results list | WebFetch. Only what was *opened* counts as a source |
| Looks at how others built it | `GitHub`: find repositories, see one's README and files, read a file |
| Writes it down, and where it came from | `Study note`: one finding, one question, one source |
| Tries it | `checked`: what was run, and what it showed |
| Can say it back in their own words | `Study finish` |
| Remembers it next time | `Study keep` saves a guide; later sessions are told it exists |

## What the harness enforces

A prompt can ask a model to do all that; the harness can check it.

1. **A source must have been opened.** Zwans watches the session's own calls. A note citing a
   page nobody fetched is refused. This is the main guard against made-up references.
2. **Finishing has a bar:** every question answered or named as unsure, three sources from at
   least two places, a repository read or a reason why not, and something tried, which means a
   program really ran while it studied.
3. **The bar isn't a trap.** After two refusals the third finish is taken, and the guide says
   what it lacks. A small local model must not loop here forever.

## Being remembered at the right moment

A list of topics in the system prompt isn't enough for a small model. In the `skill-library`
branch's tests, qwen3.5:4b opened a listed skill in 0 of 8 tasks that called for one, and in 8
of 8 when a line beside the message named the exact call (one try each). So a message that's
about a kept topic gets such a line, with the topic and nothing else from the guide.

## Surviving compaction

A summary is written by a model, and drops things. A study is data: the questions, the
findings, their sources. So when the context is compacted Zwans puts the study back itself,
word for word, after the summary. The same goes for a goal. It is saved with the session too,
so resuming or forking keeps it.

## Safety

What's read is untrusted, and a guide outlives the session that wrote it. That makes it a way
to plant instructions for later. So:

- keeping a guide is judged as a write: it asks, and the person sees the guide first;
- the system prompt lists only topics, in plain letters and digits, never text from a guide;
- a guide that is loaded counts as untrusted content, like the pages it came from;
- the GitHub tool sends no token, so it only ever sees what's public.
