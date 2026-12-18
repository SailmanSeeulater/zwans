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
  Download,
  ImageIcon,
  LoaderCircle,
  X,
  type LucideIcon,
} from "lucide-react";
import { createContext, useContext, useEffect, useRef, useState } from "react";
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
  if (path.endsWith(".mp4")) {
    return (
      <span className="media-made">
        <video className={className} src={url} aria-label={alt} controls loop muted playsInline autoPlay={!lessMotion()} />
        <SaveLink url={url} name={path.split("/").at(-1) ?? "video.mp4"} />
      </span>
    );
  }
  return <Zoomable url={url} alt={alt} className={className} name={named(path, alt)} />;
}

function lessMotion(): boolean {
  const { motion } = document.documentElement.dataset;
  return motion === "reduced" || (motion !== "full" && window.matchMedia("(prefers-reduced-motion: reduce)").matches);
}

/** What a saved picture is called: its own name, when its address has one. */
function named(path: string, alt: string): string {
  const own = decodeURIComponent(path.split("/").at(-1) ?? "");
  return /^[^?]+\.\w+$/.test(own) ? own : `${alt.replace(/[^\w.-]+/g, "-").slice(0, 60) || "picture"}`;
}

function SaveLink({ url, name }: { url: string; name: string }) {
  return (
    <a className="media-save" href={url} download={name} title={`Save ${name}`} onClick={(e) => e.stopPropagation()}>
      <Download size={13} aria-hidden="true" />
      Save
    </a>
  );
}

/** A picture that opens to the window's size when it's clicked. Not in a new tab: the desktop
 * app has none, so there a link to the picture did nothing. */
function Zoomable({ url, alt, className, name }: { url: string; alt: string; className?: string; name: string }) {
  const dialog = useRef<HTMLDialogElement>(null);
  return (
    <>
      <button className="media-link" onClick={() => dialog.current?.showModal()} aria-label={`${alt || "Picture"}: show it larger`}>
        {/* An object URL of the server's bytes; next/image can't fetch it with the token. */}
        {/* eslint-disable-next-line @next/next/no-img-element */}
        <img className={className} src={url} alt={alt} />
      </button>
      <dialog
        ref={dialog}
        className="media-zoom"
        aria-label={alt || "Picture"}
        onClick={() => dialog.current?.close()}
        // Escape closes it, and mustn't also stop the turn.
        onKeyDown={(e) => e.stopPropagation()}
      >
        {/* eslint-disable-next-line @next/next/no-img-element */}
        <img src={url} alt={alt} />
        <SaveLink url={url} name={name} />
      </dialog>
    </>
  );
}

/** What a call made: a picture, a GIF or a video, from Zwans's pictures folder. It's kept, so
 * it shows in a session opened again too. */
export function ResultMedia({ name }: { name: string }) {
  const session = useContext(MediaSessionContext);
  if (!session) return null;
  const alt = name.endsWith(".mp4") ? "The video it made" : "The picture it made";
  return (
    <div className="result-images">
      <ServerImage path={`/api/media/${encodeURIComponent(name)}`} alt={alt} className="result-image" />
    </div>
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
