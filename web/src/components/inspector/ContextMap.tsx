"use client";

import { Pause, Play } from "lucide-react";
import { useEffect, useMemo, useRef, useState, type KeyboardEvent } from "react";
import { contextTotal, counted } from "@/lib/calls";
import { piecesAt, tilesFor } from "@/lib/context";
import { pct, tokens } from "@/lib/format";
import { squarify } from "@/lib/treemap";
import { Rolling } from "../Impact";
import { PARTS } from "../UnderTheHood";
import { Empty, type InspectorProps } from "./Inspector";

const W = 1000;
const H = 440;
const STEP = 900; // ms on each call while the calls play through

/** Draft 09: the request of one model call as a map, each tile sized by its tokens. */
export function ContextMap({ events, data, status }: InspectorProps) {
  const main = data.calls.filter((c) => c.purpose === "turn" && !c.subagent);
  const [picked, setPicked] = useState<number | null>(null);
  const [playing, setPlaying] = useState(false);
  const [looking, setLooking] = useState<string | null>(null); // the tile under the pointer, or focused
  const map = useRef<HTMLDivElement>(null);
  const index = Math.min(picked ?? main.length - 1, main.length - 1);
  const call = main[index];

  const tiles = useMemo(() => {
    if (!call) return [];
    const all = tilesFor(call.context, piecesAt(events, index));
    // Lay out the four parts first, then each part's pieces inside its own rectangle.
    const parts = squarify(
      PARTS.map((p) => ({ key: p.key, value: call.context[p.key] })),
      { x: 0, y: 0, w: W, h: H },
    );
    return parts.flatMap((part) =>
      squarify(
        all.filter((t) => t.part === part.key),
        part.rect,
      ),
    );
  }, [call, events, index]);

  // From one call to the next, up to the latest, where it follows along again.
  const last = main.length - 1;
  useEffect(() => {
    if (!playing) return;
    const timer = setTimeout(() => {
      if (index >= last - 1) {
        setPlaying(false);
        setPicked(null);
      } else setPicked(index + 1);
    }, STEP);
    return () => clearTimeout(timer);
  }, [playing, index, last]);

  if (!call) return <Empty>Nothing has been sent to the model yet. The map appears after the first call.</Empty>;

  const total = contextTotal(call.context);
  const compactAt = status?.compact_at ?? 200_000;
  const cachedShare = counted(call) ? call.cacheRead / counted(call) : 0;
  const cheaper = call.prices && call.prices.cache_read ? Math.round(call.prices.input / call.prices.cache_read) : null;

  const tile = tiles.find((t) => t.id === looking);
  const reach = tile ?? tiles[0]; // one stop for Tab; the arrows go from tile to tile
  const onArrow = (event: KeyboardEvent<HTMLDivElement>) => {
    const step = { ArrowRight: 1, ArrowDown: 1, ArrowLeft: -1, ArrowUp: -1 }[event.key];
    if (step === undefined || !reach) return;
    event.preventDefault();
    const next = (tiles.indexOf(reach) + step + tiles.length) % tiles.length;
    map.current?.querySelectorAll<HTMLElement>(".tile")[next]?.focus();
  };

  return (
    <div className="inspect-grid">
      <section className="panel glass">
        <div className="row" style={{ justifyContent: "space-between", alignItems: "baseline" }}>
          <div>
            <h1 style={{ margin: 0 }}>
              <Rolling value={total.toLocaleString()} /> tokens in context
            </h1>
            <p className="muted">
              Call {call.n}, turn {call.turn} · {pct(total / compactAt)} of the way to the {tokens(compactAt)} compaction
              point
            </p>
          </div>
          {main.length > 1 && (
            <div className="row small map-calls">
              <button
                className="button button-quiet icon-button"
                onClick={() => {
                  if (!playing && index >= last) setPicked(0);
                  setPlaying(!playing);
                }}
                aria-label={playing ? "Pause" : "Play the calls through"}
                title={playing ? "Pause" : "Watch the context fill, call by call"}
              >
                {playing ? <Pause size={13} aria-hidden="true" /> : <Play size={13} aria-hidden="true" />}
              </button>
              <input
                type="range"
                min={0}
                max={main.length - 1}
                value={index}
                onChange={(e) => {
                  const to = Number(e.target.value);
                  setPlaying(false);
                  setPicked(to >= last ? null : to); // at the latest, new calls carry it on
                }}
                aria-label="Which model call to show"
              />
              <span className="mono">
                #<Rolling value={String(call.n)} />
              </span>
            </div>
          )}
        </div>
        <div
          ref={map}
          className="treemap"
          role="group"
          aria-label={`Context of call ${call.n}. Arrow keys go through it.`}
          data-looking={tile ? "" : undefined}
          onPointerLeave={() => setLooking(null)}
          onKeyDown={onArrow}
        >
          {tiles.map((t) => {
            const part = PARTS.find((p) => p.key === t.part)!;
            const small = t.rect.w < 90 || t.rect.h < 44;
            return (
              <div
                key={t.id}
                className={`tile ${t.fresh ? "tile-fresh" : ""}`}
                role="img"
                tabIndex={t === reach ? 0 : -1}
                data-on={t === tile || undefined}
                aria-label={`${t.label}: about ${Math.round(t.value).toLocaleString()} tokens, ${pct(t.value / total)}${t.fresh ? ", new since the last call" : ""}`}
                onPointerEnter={() => setLooking(t.id)}
                onFocus={() => setLooking(t.id)}
                onBlur={() => setLooking(null)}
                style={{
                  left: `${(t.rect.x / W) * 100}%`,
                  top: `${(t.rect.y / H) * 100}%`,
                  width: `${(t.rect.w / W) * 100}%`,
                  height: `${(t.rect.h / H) * 100}%`,
                  background: part.color,
                  color: part.ink,
                }}
              >
                {!small && (
                  <>
                    <span className="tile-label">{t.label}</span>
                    <span className="mono tile-value">{tokens(t.value)}</span>
                  </>
                )}
              </div>
            );
          })}
        </div>
        <p className="map-says small" aria-hidden="true">
          {tile ? (
            <span key={tile.id} className="ctx-says-in">
              <strong>{Math.round(tile.value).toLocaleString()}</strong>{" "}
              <span className="muted">
                tokens, {pct(tile.value / total)} · {tile.label}
                {tile.fresh ? " · new since the call before" : ""}
              </span>
            </span>
          ) : (
            <span key="none" className="ctx-says-in muted">
              Point at a tile to see what it is.
            </span>
          )}
        </p>
      </section>

      <aside className="panel glass inspect-side">
        <ul className="key-list">
          {[...PARTS].reverse().map((p) => (
            <li key={p.key} title={p.about}>
              <span className="swatch" style={{ background: p.color }} />
              <span className="key-name">{p.label}</span>
              <span className="mono muted">{tokens(call.context[p.key])}</span>
            </li>
          ))}
          <li>
            <span className="swatch swatch-fresh" />
            <span className="key-name">New since the call before</span>
          </li>
        </ul>
        <h3>Cached prefix</h3>
        <p>
          <span className="stat-value">
            <Rolling value={pct(cachedShare)} />
          </span>{" "}
          <span className="muted small">of the request, {tokens(call.cacheRead)} tokens</span>
        </p>
        <div className="cached-bar" aria-hidden="true">
          <span style={{ scale: `${cachedShare} 1` }} />
        </div>
        <p className="muted small">
          Read from the cache{cheaper ? `, at 1/${cheaper} of the input price` : ""}. {tokens(call.cacheWrite)} written to it,{" "}
          {tokens(call.input)} sent at the full price.
        </p>
        <p className="muted small">
          The total is the API&apos;s own count. How it divides is estimated from the length of the text.
        </p>
      </aside>
    </div>
  );
}
