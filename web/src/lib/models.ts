import type { ModelDetails } from "./api";

/** What each kind means, for the mark's tooltip. */
export const ABOUT_KINDS: Record<string, string> = {
  coder: "trained for code",
  vision: "reads images as well as text (multimodal)",
  thinking: "reasons before it answers",
  instruct: "tuned to follow instructions, rather than a base model",
  abliterated: "its refusals were removed after training",
  uncensored: "trained to refuse less",
  embedding: "turns text into numbers for search, and can't chat",
};

/** A download's size as Ollama shows it: "19 GB", "4.7 GB", "274 MB". */
export function diskSize(bytes: number): string {
  if (bytes < 1e9) return `${Math.round(bytes / 1e6)} MB`;
  const gb = bytes / 1e9;
  return `${gb >= 10 ? Math.round(gb) : gb.toFixed(1)} GB`;
}

/** Tokens a second as a number worth reading: "52 tok/s", or "3.4 tok/s" when it's that slow. */
export function speedOf(speed: number): string {
  return `${speed >= 9.95 ? Math.round(speed) : speed.toFixed(1)} tok/s`;
}

/** A model's kinds and whether it calls tools, as the short marks beside its name. */
export function marks(details: Pick<ModelDetails, "kinds" | "tools">): string[] {
  const found = [...details.kinds];
  if (details.tools === false) found.push("no tools");
  return found;
}

/** Everything known of a model in a sentence or two, for a tooltip. */
export function aboutModel(details: ModelDetails): string {
  const parts = details.kinds.map((k) => `${k}: ${ABOUT_KINDS[k] ?? k}`);
  if (details.tools === true) parts.push("tools: it can call tools, which an agent needs");
  if (details.tools === false) parts.push("no tools: it can't call tools, so it can chat but not work on files");
  const build = [details.parameters && `${details.parameters} parameters`, details.quant].filter(Boolean).join(", ");
  if (build) parts.push(build);
  if (details.fit) parts.push(`${details.fit}: ${details.fit_note}`);
  return parts.join("\n");
}
