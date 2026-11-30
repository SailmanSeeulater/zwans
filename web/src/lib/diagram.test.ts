import { describe, expect, it } from "vitest";
import { mermaidSource } from "./diagram";

describe("mermaidSource", () => {
  it("takes out directives that would reconfigure Mermaid", () => {
    const code = '%%{init: {"securityLevel": "loose", "theme": "forest"}}%%\nflowchart LR\n  A --> B';
    expect(mermaidSource(code)).toBe("flowchart LR\n  A --> B");
    expect(mermaidSource("flowchart LR\n  A --> B %%{ init: {} }%%")).toBe("flowchart LR\n  A --> B");
  });

  it("keeps a front matter title and drops its config", () => {
    const code = "---\ntitle: Request flow\nconfig:\n  securityLevel: loose\n---\nsequenceDiagram\n  A->>B: hi";
    expect(mermaidSource(code)).toBe("---\ntitle: Request flow\n---\nsequenceDiagram\n  A->>B: hi");
    expect(mermaidSource("---\nconfig:\n  theme: dark\n---\npie\n  \"a\": 1")).toBe('pie\n  "a": 1');
  });

  it("leaves an ordinary diagram alone", () => {
    expect(mermaidSource("graph TD\n  A[Start] --> B{Ok?}")).toBe("graph TD\n  A[Start] --> B{Ok?}");
  });
});
