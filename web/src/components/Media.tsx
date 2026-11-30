"use client";

import {
  File,
  FileArchive,
  FileImage,
  FileMusic,
  FileSpreadsheet,
  FileText,
  FileType,
  FileVideoCamera,
  ImageIcon,
  LoaderCircle,
  X,
  type LucideIcon,
} from "lucide-react";
import { createContext, useContext, useEffect, useState } from "react";
import { fetchImage } from "@/lib/api";
import { describeAttachment, imageSource, type FileKind } from "@/lib/attachments";

/** The session whose pictures a conversation shows: tool results and workspace files are
 * fetched from it. Null in a transcript, where only pictures inside the reply show. */
export const MediaSessionContext = createContext<string | null>(null);

const ICONS: Record<FileKind, LucideIcon> = {
  image: FileImage,
  pdf: FileType,
  text: FileText,
  data: FileSpreadsheet,
  video: FileVideoCamera,
  audio: FileMusic,
  archive: FileArchive,
  document: FileText,
  other: File,
};

/** A file attached to a message: its icon (or picture), name, kind and size, and a button
 * to take it off while it's still in the composer. */
export function FileChip({
  name,
  kind,
  size,
  how,
  thumbnail,
  busy,
  onRemove,
}: {
  name: string;
  kind: FileKind;
  size: number;
  how?: "inline" | "saved";
  thumbnail?: string;
  busy?: boolean;
  onRemove?: () => void;
}) {
  const Icon = ICONS[kind];
  const upload = how ? { path: "", how } : undefined;
  return (
    <div className="file-chip" data-kind={kind} data-busy={busy || undefined} title={name}>
      {thumbnail ? (
        // A data: URL thumbnail; next/image has nothing to optimize here.
        // eslint-disable-next-line @next/next/no-img-element
        <img className="file-chip-thumb" src={thumbnail} alt="" />
      ) : (
        <span className="file-chip-icon" aria-hidden="true">
          {busy ? <LoaderCircle size={15} className="spin" /> : <Icon size={15} />}
        </span>
      )}
      <span className="file-chip-text">
        <span className="file-chip-name">{name}</span>
        <span className="file-chip-detail">{busy ? "Uploading…" : describeAttachment({ kind, size, upload })}</span>
      </span>
      {onRemove && (
        <button className="file-chip-remove" onClick={onRemove} aria-label={`Remove ${name}`} title="Remove">
          <X size={12} aria-hidden="true" />
        </button>
      )}
    </div>
  );
}

/** A picture the server hands out with the token, such as one a tool returned. */
function ServerImage({ path, alt, className }: { path: string; alt: string; className?: string }) {
  const [url, setUrl] = useState<string | null>(null);
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    let made: string | null = null;
    let live = true;
    fetchImage(path)
      .then((objectUrl) => {
        made = objectUrl;
        if (live) setUrl(objectUrl);
        else URL.revokeObjectURL(objectUrl);
      })
      .catch(() => live && setFailed(true));
    return () => {
      live = false;
      if (made) URL.revokeObjectURL(made);
    };
  }, [path]);
  if (failed) {
    return (
      <span className="media-missing">
        <ImageIcon size={13} aria-hidden="true" />
        {alt || "A picture"} isn&apos;t available any more.
      </span>
    );
  }
  if (!url) return <span className={`media-loading ${className ?? ""}`} aria-label={`Loading ${alt || "a picture"}`} />;
  return (
    <a href={url} target="_blank" rel="noreferrer" className="media-link">
      {/* An object URL of the server's bytes; next/image can't fetch it with the token. */}
      {/* eslint-disable-next-line @next/next/no-img-element */}
      <img className={className} src={url} alt={alt} />
    </a>
  );
}

/** The pictures a tool's result carried (a screenshot, a page of a PDF, a video's frames),
 * under its call, where they can be seen without opening it. */
export function ResultImages({ callId, count }: { callId: string; count: number }) {
  const session = useContext(MediaSessionContext);
  if (!session || count <= 0) return null;
  const base = `/api/sessions/${encodeURIComponent(session)}/results/${encodeURIComponent(callId)}/images`;
  return (
    <div className="result-images">
      {Array.from({ length: count }, (_, n) => (
        <ServerImage key={n} path={`${base}/${n}`} alt={`Picture ${n + 1} from the result`} className="result-image" />
      ))}
    </div>
  );
}

/** A picture in a reply's Markdown. One inside the reply shows as it is, one in the session's
 * folder is fetched from it, and one on the web waits to be asked for (lib/attachments.ts). */
export function MarkdownImage({ src, alt }: { src?: string | Blob; alt?: string }) {
  const session = useContext(MediaSessionContext);
  const [shown, setShown] = useState(false);
  const source = imageSource(typeof src === "string" ? src : null);
  const label = alt || "picture";
  if (!source) return <span className="media-missing">[{label}]</span>;
  if (source.kind === "inline") {
    // eslint-disable-next-line @next/next/no-img-element
    return <img className="reply-image" src={source.url} alt={alt ?? ""} />;
  }
  if (source.kind === "workspace") {
    if (!session) return <span className="media-missing">[{label}: {source.path}]</span>;
    const path = `/api/sessions/${encodeURIComponent(session)}/image?path=${encodeURIComponent(source.path)}`;
    return <ServerImage path={path} alt={alt ?? source.path} className="reply-image" />;
  }
  if (!shown) {
    return (
      <button
        className="media-ask"
        onClick={() => setShown(true)}
        title={`Loading it lets ${source.host} know it was seen. ${source.url}`}
      >
        <ImageIcon size={14} aria-hidden="true" />
        <span>
          Show {alt ? <q>{alt}</q> : "the picture"} from <span className="mono">{source.host}</span>
        </span>
      </button>
    );
  }
  return (
    <a href={source.url} target="_blank" rel="noreferrer" className="media-link">
      {/* eslint-disable-next-line @next/next/no-img-element */}
      <img className="reply-image" src={source.url} alt={alt ?? ""} referrerPolicy="no-referrer" />
    </a>
  );
}
