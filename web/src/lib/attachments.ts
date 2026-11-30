/**
 * Files attached to a prompt, pictures in replies, and what undoing turns would put back.
 * Kept apart from the components so the rules can be tested.
 *
 * Any file can be attached. An image the API takes goes with the message as itself. Every
 * other file is uploaded to the session's workspace (.zwans/attachments/), and the server
 * decides how it reaches the model: short text inside the message, anything else named by
 * its path with the tool that opens it (src/zwans/attachments.py).
 */

import type { FileChange, UndoableTurn } from "./api";

/** The types the API takes as images. The server checks the bytes again, whatever the name says. */
export const IMAGE_TYPES = ["image/png", "image/jpeg", "image/gif", "image/webp"];
/** The API's limit is 5 MB once base64-encoded. */
export const MAX_IMAGE_BYTES = 3_750_000;
export const MAX_IMAGES = 5;
/** An upload; the server holds to the same. */
export const MAX_FILE_BYTES = 100_000_000;
export const MAX_FILES = 10;

export type FileKind = "image" | "pdf" | "text" | "data" | "video" | "audio" | "archive" | "document" | "other";

export const KIND_LABEL: Record<FileKind, string> = {
  image: "Image",
  pdf: "PDF",
  text: "Text",
  data: "Data",
  video: "Video",
  audio: "Audio",
  archive: "Archive",
  document: "Document",
  other: "File",
};

export interface Attachment {
  /** For React's list, and for removing the right one. */
  key: string;
  name: string;
  kind: FileKind;
  size: number;
  /** An image that goes as itself: base64 without the data: prefix, and a data: URL to show. */
  image?: { data: string; url: string };
  /** A file uploaded to the workspace: where it is, and whether it goes inside the message. */
  upload?: { path: string; how: "inline" | "saved" };
  /** Still uploading: the message waits for it. */
  busy?: boolean;
}

/** A file on a sent message, as the server lists it. */
export interface SentFile {
  name: string;
  kind: FileKind;
  size: number;
  path: string;
}

const EXTENSIONS: [FileKind, string[]][] = [
  ["pdf", ["pdf"]],
  ["data", ["csv", "tsv", "jsonl", "ndjson", "parquet", "xlsx"]],
  ["video", ["mp4", "mov", "m4v", "webm", "mkv", "avi", "mpg", "mpeg", "wmv"]],
  ["audio", ["mp3", "wav", "m4a", "aac", "flac", "ogg", "oga", "opus", "aiff", "wma"]],
  ["document", ["doc", "docx", "ppt", "pptx", "xls", "odt", "ods", "odp", "rtf", "pages", "key", "numbers", "epub"]],
  ["archive", ["zip", "tar", "gz", "tgz", "bz2", "xz", "7z", "rar", "jar", "whl"]],
  ["image", ["png", "jpg", "jpeg", "gif", "webp", "heic", "heif", "bmp", "tif", "tiff", "avif"]],
];

/** What a file looks like before the server has seen it, from its type and name: for its
 * chip while it uploads. The server tells from the bytes, and its word is kept. */
export function kindOf(file: { name: string; type: string }): FileKind {
  const extension = file.name.toLowerCase().split(".").pop() ?? "";
  for (const [kind, extensions] of EXTENSIONS) if (extensions.includes(extension)) return kind;
  if (file.type === "application/pdf") return "pdf";
  for (const kind of ["image", "video", "audio"] as const) if (file.type.startsWith(`${kind}/`)) return kind;
  if (file.type.startsWith("text/") || /json|xml|javascript|yaml|toml|sql/.test(file.type)) return "text";
  return file.type ? "other" : "text"; // code files often come with no type at all
}

/** Whether a file goes with the message as an image, not as an upload. */
export function sendsAsImage(file: { type: string }): boolean {
  return IMAGE_TYPES.includes(file.type);
}

/** Why a file can't be attached, or null when it can. */
export function attachProblem(file: { name: string; type: string; size: number }, attached: Attachment[]): string | null {
  const name = file.name || "The pasted file";
  if (file.size === 0) return `${name} is empty.`;
  if (sendsAsImage(file)) {
    if (file.size > MAX_IMAGE_BYTES) {
      return `${name} is ${formatSize(file.size)}; images can be at most ${MAX_IMAGE_BYTES / 1_000_000} MB.`;
    }
    if (attached.filter((a) => a.image).length >= MAX_IMAGES) return `A message can carry at most ${MAX_IMAGES} images.`;
    return null;
  }
  if (file.size > MAX_FILE_BYTES) {
    return `${name} is ${formatSize(file.size)}; files can be at most ${formatSize(MAX_FILE_BYTES)}. Copy a bigger one into the project folder and name it in your message.`;
  }
  if (attached.filter((a) => a.upload || !a.image).length >= MAX_FILES) return `A message can carry at most ${MAX_FILES} files.`;
  return null;
}

/** "532 B", "48 KB", "3.2 MB". */
export function formatSize(bytes: number): string {
  if (bytes < 1000) return `${bytes} B`;
  if (bytes < 1_000_000) return `${Math.round(bytes / 1000)} KB`;
  const mb = bytes / 1_000_000;
  return `${mb < 10 ? mb.toFixed(1).replace(/\.0$/, "") : Math.round(mb)} MB`;
}

/** What the chip under a file says: "PDF · 1.2 MB", and how it goes once it's uploaded. */
export function describeAttachment(attachment: Pick<Attachment, "kind" | "size" | "upload">): string {
  const parts = [KIND_LABEL[attachment.kind], formatSize(attachment.size)];
  if (attachment.upload) parts.push(attachment.upload.how === "inline" ? "sent in the message" : "saved in the workspace");
  return parts.join(" · ");
}

export function readImage(file: File): Promise<{ data: string; url: string }> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => {
      const url = String(reader.result);
      resolve({ data: url.slice(url.indexOf(",") + 1), url });
    };
    reader.onerror = () => reject(new Error(`Couldn't read ${file.name}.`));
    reader.readAsDataURL(file);
  });
}

/** Where a picture in a reply comes from, which decides how it's shown:
 * - inline: a data: URL of an image type, shown as it is;
 * - remote: on the web, shown only when asked, since loading it tells that server it was seen,
 *   and a reply steered by a planted instruction could put anything in its address;
 * - workspace: a path in the session's folder, fetched through the server.
 * Anything else (javascript:, file:, an SVG data: URL) isn't shown. */
export type ImageSource =
  | { kind: "inline"; url: string }
  | { kind: "remote"; url: string; host: string }
  | { kind: "workspace"; path: string };

export function imageSource(src: string | undefined | null): ImageSource | null {
  const url = (src ?? "").trim();
  if (!url) return null;
  if (/^data:image\/(png|jpe?g|gif|webp);base64,/i.test(url)) return { kind: "inline", url };
  if (/^https?:\/\//i.test(url)) {
    try {
      return { kind: "remote", url, host: new URL(url).host };
    } catch {
      return null;
    }
  }
  if (/^[a-z][a-z0-9+.-]*:/i.test(url) || url.startsWith("//")) return null; // another scheme
  let path = url.split(/[?#]/)[0] ?? "";
  try {
    path = decodeURIComponent(path);
  } catch {
    // keep it as written
  }
  path = path.replace(/^\.\//, "");
  return path ? { kind: "workspace", path } : null;
}

/** The files undoing `turn` and every later turn would change, each once, with what it
 * changed in the first of those turns that touched it. */
export function changesFrom(turns: UndoableTurn[], turn: number): FileChange[] {
  const seen = new Map<string, FileChange>();
  for (const t of [...turns].sort((a, b) => a.turn - b.turn)) {
    if (t.turn < turn) continue;
    for (const change of t.changes) if (!seen.has(change.path)) seen.set(change.path, change);
  }
  return [...seen.values()];
}

/** "Removed notes.md, which was new; restored calc.py.", from what undoing changed. */
export function describeUndo(undone: FileChange[]): string {
  if (undone.length === 0) return "No files had changed since then.";
  const removed = undone.filter((c) => c.status === "deleted").map((c) => c.path);
  const restored = undone.filter((c) => c.status !== "deleted").map((c) => c.path);
  const parts: string[] = [];
  if (removed.length) parts.push(`removed ${names(removed)}, which ${removed.length === 1 ? "was" : "were"} new`);
  if (restored.length) parts.push(`restored ${names(restored)}`);
  const text = parts.join("; ");
  return `${text.charAt(0).toUpperCase()}${text.slice(1)}.`;
}

function names(paths: string[], shown = 4): string {
  const parts = paths.slice(0, shown);
  if (paths.length > shown) parts.push(`${paths.length - shown} more`);
  return parts.join(", ");
}
