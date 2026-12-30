# Models

Choosing a Claude model, or using local, open-source and rented ones.

**On this page:** [Choosing a model](#choosing-a-model) · [Other models: local, open-source, rented](#other-models-local-open-source-rented) · [Budgets and prices](#budgets-and-prices)

## Choosing a model

Zwans uses Claude Opus 5.6 at medium effort unless told otherwise. Pick another for one
session with `--model`, switch in the chat with `/model <name>` (`/model` alone lists them),
or set `model` (and `effort`) in `~/.zwans/config.toml` to change the default:

| Model | Input / output, per million tokens | Good for |
|---|---|---|
| `claude-opus-5-6` (default) | $4 / $20 | Everyday coding: strong and fast |
| `claude-fable-5-2` | $8 / $40 | The hardest, longest tasks, when Opus falls short |
| `claude-sonnet-5-6` | $2 / $10 | Most tasks at half Opus's price |
| `claude-haiku-5-5` | $0.10 / $0.50 | Quick, simple tasks for almost nothing |

Anthropic requires 30-day data retention for Opus 5.6. If your organization has zero data
retention, set `model = "claude-opus-5-5"`.

New Claude models show up by themselves: `/model`, `zwans models` and the web UI's list ask
Anthropic which ones your account can use (at most once an hour, for free), with older versions
folded away. Offline, they show the last answer. Until Zwans knows a new model's price, it
counts the dearest price of that line, so a budget still stops it, and says the price is a
guess. Older models such as `claude-haiku-4-5` work by name. Cache reads cost far less than fresh input, so a long session costs less per turn
than these prices suggest. `effort` (`low` to `max`) trades thinking for speed and cost.

## Other models: local, open-source, rented

Zwans also runs any model behind an OpenAI-compatible API, which covers servers on your own
machine, hosted open models, rented GPUs and other labs' APIs. Name such a model
`<provider>/<model ID>`, using the model ID the server itself uses:

```bash
zwans models                                   # every provider, and what's ready
zwans models openrouter                        # one provider's whole list
zwans recommend                                # which local model suits this machine
zwans recommend --measure                      # the same, after timing each model
zwans --model ollama/qwen3-coder:30b           # a model on this machine, free
zwans --model openrouter/qwen/qwen3-coder      # a hosted open model
```

In a session, `/model ollama/qwen2.5-coder:7b` switches to it, and `/model claude-opus-5-6`
switches back; the conversation carries over both ways. In the web UI, the model name in a
session's header opens a menu that does the same, and the model chip on the home screen opens
the same list to choose the model before a session or chat starts. It lists Claude's models,
whatever your local servers have, and takes any `<provider>/<model ID>` you type. Under each
local model it says what the model is and how big, marks the one that suits this machine, and
warns when one is tight, slow or too big.

**Which local model to use.** `zwans recommend` reads this machine (its chip, its memory,
its graphics card and the free disk), then says which of the models you already have to use
and names up to two more worth pulling:

```text
This machine: Apple M5 · 32 GB shared with graphics

ollama: Ollama, on this machine
  ollama/molmo3:8b  vision · no tools · nvfp4 · 7.4 GB · 18 tok/s · short context
    holds 16,384 tokens of conversation, and agent work needs 32,000
  ollama/qwen2.5-coder:7b  coder · instruct · tools · 7.6B Q4_K_M · 4.7 GB · 26 tok/s · fits
  ollama/qwen3-coder:30b  coder · instruct · tools · 30.5B Q4_K_M · 19 GB · 52 tok/s · fits

Use ollama/qwen3-coder:30b
  The largest model here that can call tools and fits in memory, at 52 tokens a second, and it's trained for code.

Worth pulling
  ollama pull qwen3.8:27b  vision · thinking · tools · 19 GB · fits
```

- **Kinds.** Each model is marked with what it is: `coder` (trained for code), `vision`
  (reads images as well as text, which is what multimodal means in practice), `thinking`
  (reasons before answering), `instruct` (tuned to follow instructions, not a base model),
  `abliterated` or `uncensored` (refusals removed or reduced), and `tools` or `no tools`.
  Ollama says what each of its models can do, and its file says what it was tuned for.
  Other servers give only a name, so for them the kinds are read from the name, and a
  name is a hint. `zwans models`, `/model` and the web UI's model list show the same marks.
- **Fits.** A model needs about its file's size, a tenth more, and 1.5 GB for the
  conversation. On Apple silicon it `fits` in three-quarters of the memory, is `tight` up to
  nine-tenths, and is `too big` past that. With a graphics card it `fits` in the card's own
  memory and is `slow` when part must run on the processor. With neither, every model is
  `slow` or `too big`. This is arithmetic, not a measurement.
- **Context.** A model that can't hold 32,000 tokens of conversation is marked
  `short context` and never picked, however well it fits: Zwans's own prompt and tools take
  several thousand tokens before the task starts. The same goes for a model its server runs
  with less than that, which timing finds out; the note then says how to raise it.
- **Speed.** `zwans recommend --measure` times each of Ollama's models that could run here:
  it runs one short prompt, reads how fast the tokens came, then unloads the model unless it
  was already loaded. Seven models took a minute and a half on a 32 GB Mac. The results are
  kept in `~/.zwans/measured.json` and shown as `52 tok/s` wherever models are listed; a
  model pulled again is a new build, so its old timing is dropped. A measurement beats the
  arithmetic: under 10 tokens a second is `slow` whatever the size said, and a model the
  arithmetic called slow that measures faster `fits`. A short prompt is the best case, and a
  long conversation runs slower.
- **The pick.** Only models that can call tools and hold a long conversation count, since
  an agent can't work without either. One that fits beats one that's tight or slow, then the
  larger wins, with a coder counted as a quarter larger. Size stands in for ability, which is
  only roughly true.
- **Worth pulling** comes from a short list in `src/zwans/providers/local.py`, kept by hand
  and dated, so it goes stale: check ollama.com before trusting it for long.

| Provider | Where | Key |
|---|---|---|
| `ollama` | Ollama on this machine (`localhost:11434`) | none |
| `lmstudio` | LM Studio's server (`localhost:1234`) | none |
| `llamacpp` | llama.cpp's `llama-server` (`localhost:8080`) | none |
| `vllm` | vLLM (`localhost:8000`) | `VLLM_API_KEY`, if it was started with one |
| `openrouter` | OpenRouter: hundreds of models, one key | `OPENROUTER_API_KEY` |
| `together`, `fireworks`, `groq`, `deepinfra` | Hosted open models | `TOGETHER_API_KEY`, `FIREWORKS_API_KEY`, `GROQ_API_KEY`, `DEEPINFRA_API_KEY` |
| `deepseek`, `mistral`, `openai`, `gemini`, `xai` | Those labs' own APIs | `DEEPSEEK_API_KEY`, `MISTRAL_API_KEY`, `OPENAI_API_KEY`, `GEMINI_API_KEY`, `XAI_API_KEY` |

Keys go where `ANTHROPIC_API_KEY` does: the environment, a `.env` file in the folder, or
`~/.zwans/.env`. Zwans [keeps them from the commands it runs](security.md). A server of your own, such as vLLM on a rented RunPod or Vast.ai GPU, is a
table in the config. Its models are then `runpod/<model ID>`:

```toml
[providers.runpod]
base_url = "https://<pod-id>-8000.proxy.runpod.net/v1"
api_key_env = "RUNPOD_VLLM_KEY"          # the variable holding its key
models = ["Qwen/Qwen3-Coder-30B-A3B-Instruct"]   # offered by /model and the web UI
context_window = 65536                   # compact before filling it
prices = { "Qwen/Qwen3-Coder-30B-A3B-Instruct" = [0.20, 0.80] }   # $/M input, output
```

The same settings change a built-in provider, as `[providers.ollama]` with
`context_window = 65536` after raising Ollama's own `OLLAMA_CONTEXT_LENGTH`. Ollama
defaults to a 32K context here, past which it silently drops the start of the conversation,
so Zwans compacts at 80% of `context_window`. Models on this machine cost nothing; a hosted
model's cost shows once `prices` gives it. `max_tokens` caps a reply (left to the server
otherwise), and `reasoning_effort = true` sends `effort` along (on for `openai`).

Things to know:

- Pick models trained for tool calling: Qwen3-Coder, Qwen 2.5 Coder, Devstral, GPT-OSS,
  Llama 3.3, DeepSeek V3. Running the evals with `ZWANS_MODEL=ollama/<model>` measures one
  against Claude.
- Size matters more than tools. On a 32 GB Mac, `ollama/qwen3-coder:30b` (18 GB, about 3B
  parameters active per token, so fast enough) passed 7 of 10 starter tasks, with 3% of its
  tool calls failing; the 7B Qwen models passed 0 to 2 of the same ten, with a third of
  their tool calls failing. Below about 30B, expect a local model to manage one-step
  fixes at best. Details in [docs/findings.md](findings.md).
- Some models write a tool call as JSON in their reply (`{"name": "Read", "arguments":
  {...}}`) when the server's chat template doesn't turn it into one; qwen2.5-coder on Ollama
  does. Qwen3-Coder falls back to a form of its own (`<function=Read><parameter=path>…`)
  when the server's parser misses a call, often after a sentence of preamble. Zwans makes
  the first such call to a tool it offered, in either form, into a real one and drops the
  rest of the reply, which was written without that call's result.
- A tool call whose input is broken (JSON cut off, a field misnamed, `"offset": "ten"`) is
  repaired before it runs: Zwans asks the model again for just that input, with the tool's
  schema as the required format, which Ollama, vLLM, llama.cpp and LM Studio enforce as the
  model writes. On Ollama, `qwen3-coder:30b` and `qwen2.5-coder:7b` fixed every broken call
  tried, in about a second each. A model the server can't constrain (Ollama says
  "structured output is unavailable") gets the old treatment: input that isn't JSON is asked
  for again whole, and input that doesn't fit reaches the tool, whose error it then reads.
  A call sent with no input at all, which small models do most with long files, is asked for
  again without the model seeing it, up to three times.
  A required value the model never gave isn't asked for this way, since the schema would make
  it invent one: the tool's error says what's missing, and to look it up or ask.
- A local model that ends its turn by announcing a step ("I'll now update the import."), by
  showing code it never wrote to a file, after a call whose input was wrong, with an empty
  reply, or with a file it wrote not parsing is sent back to do it, up to twice a turn
  (`follow_through`). Errors also say what a tool takes and where a guessed path's file is,
  Read opens the one file of a guessed name, and a full path missing its first slash means
  the file it would with one.
- A file any model writes is parsed, never run: Python, JSON, TOML, and JavaScript, on its own
  or in an HTML page, when Node is installed. What stops it from parsing is added to the
  call's result, unless a language server already reads the file or it didn't parse before.
  In a page it also finds a link to a section that isn't there, and a script that looks up an
  element that isn't.
- Tools kept back to save room (`tools_on_demand`) are offered to a local model from the
  start of a turn whose message asks for what one does: "which commit broke this?" brings
  `Bisect`. A small model rarely looks for a tool it can't see. With an embedding model
  installed (`ollama pull nomic-embed-text`, 274 MB), Zwans compares what the message means
  with what each tool does, which found the right one for 71 of 80 messages another model
  wrote. Without it, a table of words does it, and found 39.
- A model that keeps making a call it already made in the turn, getting the same result
  with nothing changed in between, is told each time that it learned nothing new. On the
  third repeat the turn stops with `[stopped: repeating]` rather than running on to
  `max_steps` (`repeat_limit`). The web UI then offers to hand the task to Claude, as it
  does for a turn that ran out of steps. A change (an edit, a command) resets the count,
  and numbers such as test timings are ignored when comparing results.
- Claude's web search and fetch run on Anthropic's servers, so other models get Zwans's own
  instead: `WebFetch`, and `WebSearch` once you say where to search (see
  [Web search and fetch](tools.md#web-search-and-fetch)).
- Images reach a model only if it takes them (a vision model such as Qwen2.5-VL or Gemma 3).
- A model's thinking shows as progress notes when its server streams it.

## Budgets and prices

A budget (`budget` in the config, `/budget`, or `--budget`) is checked before each model call
against what the calls so far have cost, so it can be passed by one call. It needs prices to
count with:

- **Claude models** have theirs built in, and a new one counts as the dearest of its line.
- **Models on this machine** cost nothing.
- **Hosted models** need `prices` in the config, as in the example above. Without one, Zwans
  can't tell when the budget is spent, so with a budget set it doesn't call the model, and
  says so. A model a subagent or another helper uses is only known once it has answered, so
  there it stops after that call.

Without a budget, a model with no known price runs, and its cost shows as unknown.
