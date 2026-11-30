/**
 * What a ```mermaid block's text is drawn from. Directives (`%%{init: ...}%%`, and the
 * front matter `config:` block) are taken out first: they reconfigure Mermaid from inside
 * the diagram, and a diagram the model was steered into writing shouldn't get to choose how
 * it's drawn. Mermaid already refuses to let them lower its security level; this keeps them
 * from changing anything else either, as the theme or the size limits.
 */
export function mermaidSource(code: string): string {
  let text = code.replace(/%%\{[\s\S]*?\}%%/g, "");
  // Front matter: a block between --- lines at the very start. Its title is kept.
  const front = /^\s*---\r?\n([\s\S]*?)\r?\n---\s*(\r?\n|$)/.exec(text);
  if (front) {
    const title = /^title:\s*(.+)$/m.exec(front[1] ?? "");
    text = (title ? `---\ntitle: ${title[1]}\n---\n` : "") + text.slice(front[0].length);
  }
  return text.trim();
}
