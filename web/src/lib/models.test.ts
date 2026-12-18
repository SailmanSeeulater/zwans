import { describe, expect, it } from "vitest";
import type { ModelDetails } from "./api";
import { aboutModel, diskSize, marks, speedOf } from "./models";

const details = (over: Partial<ModelDetails>): ModelDetails => ({
  kinds: [],
  tools: null,
  size: null,
  parameters: "",
  quant: "",
  context: null,
  fit: "",
  fit_note: "",
  ...over,
});

describe("diskSize", () => {
  it("reads as Ollama shows it", () => {
    expect(diskSize(18_556_701_140)).toBe("19 GB");
    expect(diskSize(4_700_000_000)).toBe("4.7 GB");
    expect(diskSize(274_000_000)).toBe("274 MB");
  });
});

describe("speedOf", () => {
  it("rounds a fast model and keeps a decimal for a slow one", () => {
    expect(speedOf(51.9)).toBe("52 tok/s");
    expect(speedOf(3.44)).toBe("3.4 tok/s");
    expect(speedOf(9.96)).toBe("10 tok/s");
  });
});

describe("marks", () => {
  it("lists the kinds, and says when a model can't call tools", () => {
    expect(marks(details({ kinds: ["coder", "instruct"], tools: true }))).toEqual(["coder", "instruct"]);
    expect(marks(details({ kinds: ["vision"], tools: false }))).toEqual(["vision", "no tools"]);
    expect(marks(details({}))).toEqual([]);
  });
});

describe("aboutModel", () => {
  it("explains each mark, the build and the fit", () => {
    const about = aboutModel(
      details({ kinds: ["coder"], tools: true, parameters: "30.5B", quant: "Q4_K_M", fit: "fits", fit_note: "needs about 21 GB of this machine's 32 GB" }),
    );
    expect(about.split("\n")).toEqual([
      "coder: trained for code",
      "tools: it can call tools, which an agent needs",
      "30.5B parameters, Q4_K_M",
      "fits: needs about 21 GB of this machine's 32 GB",
    ]);
  });
  it("says nothing of what isn't known", () => {
    expect(aboutModel(details({}))).toBe("");
  });
});
