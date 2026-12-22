"use client";

import { ArrowDown, ArrowUp, Hand, Plus, Square, StepForward, Users, X } from "lucide-react";
import { useRouter, useSearchParams } from "next/navigation";
import { useEffect, useReducer, useRef, useState, type CSSProperties } from "react";
import {
  api,
  roomSocket,
  type DemoInfo,
  type RoomAgent,
  type RoomLine,
  type RoomMessage,
  type RoomStatus,
  type SavedRoom,
} from "@/lib/api";
import { dollars, plural } from "@/lib/format";
import { useIsMac } from "@/lib/platform";
import { ago, readBudget } from "@/lib/race";
import {
  agentProblem,
  applyRoomMessage,
  askedBy,
  EMPTY,
  hueOf,
  mentionAt,
  nextAgentName,
  nextSpeaker,
  USER,
} from "@/lib/room";
import { Rolling } from "./Impact";
import { Reply } from "./Markdown";
import { ModelPicker } from "./ModelPicker";
import { useFollow } from "@/lib/useFollow";
import { ReadyButton } from "./Ready";
import { TokenMissing, useApi, useHasToken } from "./useApi";
import { Enter, ZMark } from "./Working";

const RECONNECT_MS = 1_000;
const TURN_CHOICES = [1, 3, 6, 10];
const MOST_AGENTS = 8;

/** An agent's own colour, for whatever's inside: rooms.css turns the accent by --hue. */
const colourOf = (agents: { name: string }[], name: string) => ({ "--hue": hueOf(agents, name) ?? 0 }) as CSSProperties;

/** /room/: set up a room of agents, or, with ?id=, watch one talk and join in. */
export function RoomView() {
  const id = useSearchParams().get("id");
  const hasToken = useHasToken();
  if (hasToken === false) {
    return (
      <main className="page">
        <h1>Rooms</h1>
        <TokenMissing />
      </main>
    );
  }
  if (hasToken === null) return null;
  return id ? <RoomChat key={id} id={id} /> : <RoomSetup />;
}

/** How many turns the agents take before they stop: a few choices, one plate between them. */
function Turns({ value, onChange, label }: { value: number; onChange: (turns: number) => void; label: string }) {
  return (
    <span className="room-turns">
      <span className="muted small room-turns-word" aria-hidden="true">
        Turns
      </span>
      <span className="segmented" role="radiogroup" aria-label={label}>
        {TURN_CHOICES.map((n) => (
          <button
            key={n}
            type="button"
            role="radio"
            aria-checked={value === n}
            title={`Stop after ${plural(n, "turn")}`}
            onClick={() => onChange(n)}
          >
            {n}
          </button>
        ))}
      </span>
    </span>
  );
}

// -- setting one up

const TOPICS = ["Should a small team use a monorepo?", "What would you cut from our first release?", "Argue for and against rewriting it"];

/** An agent as the form holds it: `key` follows it as others come and go. */
type Draft = RoomAgent & { key: number };

function RoomSetup() {
  const router = useRouter();
  const mac = useIsMac();
  const { data: demo } = useApi<DemoInfo>("/api/demo");
  const { data: rooms } = useApi<{ saved: SavedRoom[] }>("/api/rooms");
  const [topic, setTopic] = useState("");
  const [agents, setAgents] = useState<Draft[]>([]);
  const [turns, setTurns] = useState(6);
  const [budget, setBudget] = useState("");
  const [busy, setBusy] = useState(false);
  const [opening, setOpening] = useState<string | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const [now] = useState(() => Date.now());
  const form = useRef<HTMLFormElement | null>(null);
  const added = useRef(2); // the next agent's key

  // Two agents to start with, on the model a session would get, as soon as it's known.
  useEffect(() => {
    if (!demo || agents.length) return;
    // eslint-disable-next-line react-hooks/set-state-in-effect
    setAgents([
      { key: 0, name: "Ada", model: demo.model, persona: "" },
      { key: 1, name: "Bo", model: demo.model, persona: "" },
    ]);
  }, [demo, agents.length]);

  const change = (index: number, patch: Partial<RoomAgent>) =>
    setAgents((all) => all.map((a, i) => (i === index ? { ...a, ...patch } : a)));

  const add = () => {
    const key = added.current++;
    setAgents((all) => [
      ...all,
      { key, name: nextAgentName(all.map((a) => a.name)), model: all.at(-1)?.model ?? demo?.model ?? "", persona: "" },
    ]);
    // Who they are is what's left to say: the name and the model have answers already.
    requestAnimationFrame(() => document.getElementById(`room-persona-${key}`)?.focus());
  };

  const cap = readBudget(budget);
  const wrong = agentProblem(agents);
  const need = !topic.trim()
    ? { why: "Give them a topic", field: "room-topic" }
    : wrong
      ? { why: wrong.why, field: `room-name-${agents[wrong.index]?.key}` }
      : Number.isNaN(cap)
        ? { why: "The budget isn't an amount", field: "room-budget" }
        : agents.length === 0
          ? { why: "Still loading", field: undefined }
          : null;

  const start = async (event: React.FormEvent) => {
    event.preventDefault();
    if (need || busy) return;
    setBusy(true);
    setProblem(null);
    try {
      const room = await api<RoomStatus>("/api/rooms", {
        method: "POST",
        body: JSON.stringify({
          topic,
          agents: agents.map(({ name, model, persona }) => ({ name: name.trim(), model, persona: persona.trim() })),
          turns,
          budget: cap,
        }),
      });
      router.push(`/room/?id=${encodeURIComponent(room.id)}`);
    } catch (err) {
      setProblem(err instanceof Error ? err.message : String(err));
      setBusy(false);
    }
  };

  const open = async (roomId: string) => {
    setOpening(roomId);
    try {
      await api<RoomStatus>(`/api/rooms/${encodeURIComponent(roomId)}/open`, { method: "POST" });
      router.push(`/room/?id=${encodeURIComponent(roomId)}`);
    } catch (err) {
      setProblem(err instanceof Error ? err.message : String(err));
      setOpening(null);
    }
  };

  return (
    <main className="page room-page">
      <form ref={form} className="panel glass home-start room-start" onSubmit={start}>
        <h1>
          <Users size={20} aria-hidden="true" /> Open a room
        </h1>
        <p className="muted">Agents on different models talk it over, one at a time, and you can join in. They only talk: no tools.</p>
        <textarea
          id="room-topic"
          className="textarea home-task"
          placeholder="What should they talk about?"
          aria-label="Topic"
          value={topic}
          rows={2}
          onChange={(e) => setTopic(e.target.value)}
          onKeyDown={(e) => {
            // By way of the button, so it can say what's missing.
            if (e.key === "Enter" && (e.metaKey || e.ctrlKey)) form.current?.querySelector<HTMLElement>(".ready-button")?.click();
          }}
        />
        {!topic && (
          <div className="start-ideas" role="group" aria-label="Topics to start from">
            {TOPICS.map((idea) => (
              <button
                key={idea}
                type="button"
                className="chip"
                onClick={() => {
                  setTopic(idea);
                  document.getElementById("room-topic")?.focus();
                }}
              >
                {idea}
              </button>
            ))}
          </div>
        )}
        <div className="room-agents" role="group" aria-label="Agents, in the order they speak">
          {agents.map((agent, index) => (
            <div key={agent.key} className="room-agent-row" data-added={agent.key > 1 || undefined} style={{ ...colourOf(agents, agent.name), "--n": index } as CSSProperties}>
              {/* The dots are strung on one line, and a light goes down it: the order they speak in. */}
              <span className="room-string" aria-hidden="true">
                <span className="room-dot" />
              </span>
              <input
                id={`room-name-${agent.key}`}
                className="input room-agent-name"
                aria-label={`Agent ${index + 1}'s name`}
                aria-invalid={wrong?.index === index || undefined}
                title={wrong?.index === index ? wrong.why : undefined}
                value={agent.name}
                maxLength={24}
                spellCheck={false}
                onChange={(e) => change(index, { name: e.target.value.replace(/[^A-Za-z0-9_-]/g, "") })}
              />
              <ModelPicker model={agent.model || "choose a model"} onChoose={(model) => change(index, { model })} onError={setProblem} />
              <input
                id={`room-persona-${agent.key}`}
                className="input room-agent-persona"
                placeholder={PERSONAS[index % PERSONAS.length]}
                aria-label={`Who ${agent.name || "this agent"} is (optional)`}
                value={agent.persona}
                onChange={(e) => change(index, { persona: e.target.value })}
              />
              <button
                type="button"
                className="button button-quiet icon-button room-remove"
                aria-label={`Remove ${agent.name || "this agent"}`}
                title={agents.length <= 1 ? "A room needs at least one agent" : "Remove"}
                disabled={agents.length <= 1}
                onClick={() => setAgents((all) => all.filter((a) => a.key !== agent.key))}
              >
                <X size={14} aria-hidden="true" />
              </button>
            </div>
          ))}
          <button
            type="button"
            className="button button-quiet room-add"
            disabled={agents.length >= MOST_AGENTS}
            title={agents.length >= MOST_AGENTS ? `A room holds ${MOST_AGENTS} at most` : undefined}
            onClick={add}
          >
            <Plus size={14} aria-hidden="true" />
            {agents.length >= MOST_AGENTS ? "The room is full" : "Add an agent"}
          </button>
        </div>
        <div className="race-go">
          <span className="room-limits">
            <Turns value={turns} onChange={setTurns} label="Turns before they stop" />
            <label className="muted small room-field" title="The most the room may spend. Blank for no cap">
              Budget
              <span className="race-budget-field" data-bad={Number.isNaN(cap) || undefined}>
                $
                <input
                  id="room-budget"
                  className="mono"
                  inputMode="decimal"
                  placeholder="none"
                  aria-invalid={Number.isNaN(cap) || undefined}
                  aria-label="Budget in dollars. Blank for no cap"
                  value={budget}
                  onChange={(e) => setBudget(e.target.value)}
                />
              </span>
            </label>
          </span>
          <span className="room-go">
            <kbd className="kbd">{mac ? "⌘↵" : "Ctrl+Enter"}</kbd>
            <ReadyButton need={need?.why ?? null} field={need?.field} busy={busy ? "Opening…" : null}>
              Open the room
            </ReadyButton>
          </span>
        </div>
      </form>
      {problem && (
        <div className="notice notice-bad" role="alert">
          {problem}
        </div>
      )}

      <section className="panel glass race-earlier">
        <h2 style={{ marginTop: 0 }}>Recent rooms</h2>
        {rooms && rooms.saved.length === 0 && (
          <div className="room-none">
            <span className="room-none-seats" aria-hidden="true">
              <i />
              <i />
              <i />
            </span>
            <p className="muted">None yet. Rooms stay here, and you can pick one up where it left off.</p>
          </div>
        )}
        {rooms?.saved.map((room) => (
          <button key={room.id} className="room-row" onClick={() => void open(room.id)} disabled={opening !== null} title={room.topic}>
            <span className="room-row-dots" aria-hidden="true">
              {room.agents.map((a) => (
                <span key={a.name} className="room-dot" style={colourOf(room.agents, a.name)} />
              ))}
            </span>
            <span className="room-row-what">
              <span className="room-recent-topic">{room.topic}</span>
              <span className="muted small">{room.agents.map((a) => a.name).join(", ")}</span>
            </span>
            <span className="race-row-meta muted small">
              {opening === room.id || room.running ? (
                <span className="room-row-live">
                  <ZMark size={12} /> {opening === room.id ? "Opening" : "Talking"}
                </span>
              ) : (
                <span>
                  {plural(room.lines, "line")} · {dollars(room.dollars)}
                </span>
              )}
              <span>{ago(room.updated_at, now)}</span>
            </span>
          </button>
        ))}
      </section>
    </main>
  );
}

const PERSONAS = ["Who they are (optional): a skeptical reviewer", "Who they are (optional): new to the codebase", "Who they are (optional): the one who pays for it"];

// -- talking in one

/** Something you wanted to say while an agent had the floor. */
interface Hand {
  text: string;
  /** How many lines there were: one more, and whoever was speaking has finished. */
  after: number;
  stopping: boolean;
}

function RoomChat({ id }: { id: string }) {
  const [state, dispatch] = useReducer(applyRoomMessage, EMPTY);
  const [connection, setConnection] = useState<"connecting" | "open" | "closed">("connecting");
  const [closedWhy, setClosedWhy] = useState("");
  const [draft, setDraft] = useState("");
  const [turns, setTurns] = useState(3);
  const [hand, setHand] = useState<Hand | null>(null);
  const [settled, setSettled] = useState(false); // once what was already said is on screen
  const socket = useRef<WebSocket | null>(null);
  const scroller = useRef<HTMLDivElement | null>(null);
  const content = useRef<HTMLDivElement | null>(null);
  const box = useRef<HTMLTextAreaElement | null>(null);
  const reopened = useRef(false);
  const { atEnd, toEnd } = useFollow(scroller, content);

  useEffect(() => {
    let stopped = false;
    let retry: ReturnType<typeof setTimeout> | undefined;
    let ws: WebSocket;
    const connect = () => {
      ws = roomSocket(id);
      socket.current = ws;
      ws.onopen = () => setConnection("open");
      ws.onmessage = (message) => {
        dispatch(JSON.parse(String(message.data)) as RoomMessage);
        requestAnimationFrame(() => requestAnimationFrame(() => setSettled(true)));
      };
      ws.onclose = (event) => {
        if (stopped) return;
        if (event.code === 4404 && !reopened.current) {
          // Saved, but not open in the server (it restarted): open it again, once.
          reopened.current = true;
          api<RoomStatus>(`/api/rooms/${encodeURIComponent(id)}/open`, { method: "POST" })
            .then(() => !stopped && connect())
            .catch((err: unknown) => {
              if (stopped) return;
              setConnection("closed");
              setClosedWhy(err instanceof Error ? err.message : String(err));
            });
          return;
        }
        if (event.code === 4401 || event.code === 4404) {
          setConnection("closed");
          setClosedWhy(
            event.code === 4401
              ? "The server refused this browser's token. Open the link zwans serve printed."
              : "This room isn't open.",
          );
          return;
        }
        setConnection("connecting");
        retry = setTimeout(connect, RECONNECT_MS);
      };
    };
    connect();
    return () => {
      stopped = true;
      clearTimeout(retry);
      ws.close();
    };
  }, [id]);

  const room = state.room;
  const running = room?.running ?? false;
  const live = connection === "open" && room !== null;

  const send = (message: Record<string, unknown>) => {
    if (socket.current?.readyState === WebSocket.OPEN) socket.current.send(JSON.stringify(message));
  };

  const say = () => {
    const text = draft.trim();
    if (!text || !live || hand) return;
    // The server takes no line while an agent speaks, so yours is held until it has finished.
    if (running) setHand({ text, after: room.lines.length, stopping: false });
    else send({ type: "say", text, turns });
    setDraft("");
    toEnd();
  };

  // A raised hand: once whoever was speaking is done, the run stops, and then it's your turn.
  const lines = room?.lines.length ?? 0;
  useEffect(() => {
    if (!hand || !live) return;
    if (!running) {
      send({ type: "say", text: hand.text, turns });
      // eslint-disable-next-line react-hooks/set-state-in-effect
      setHand(null);
    } else if (lines > hand.after && !hand.stopping) {
      send({ type: "stop" });
      setHand({ ...hand, stopping: true });
    }
  }, [hand, live, running, lines, turns]);

  const mention = (name: string) => {
    setDraft((was) => {
      const kept = was.replace(/@[A-Za-z0-9_-]*$/, "");
      return `${kept}${kept && !/\s$/.test(kept) ? " " : ""}@${name} `;
    });
    box.current?.focus();
  };

  const agents = room?.agents ?? [];
  const suggestions = mentionAt(draft, agents.map((a) => a.name));
  const speaker = room?.speaking?.speaker ?? null;
  // The one being written counts, so a mention in it moves "next" as soon as it's typed.
  const said: RoomLine[] = room ? (room.speaking ? [...room.lines, { ...room.speaking, dollars: null, cut: false }] : room.lines) : [];
  const next = room ? nextSpeaker(agents, said) : null;
  const floor = speaker ?? next; // whose seat the light is on
  const holding = Boolean(draft.trim());

  return (
    <div className="session room">
      <div className="session-main">
        <header className="session-head glass">
          <Users size={16} aria-hidden="true" style={{ flexShrink: 0 }} />
          <h1 title={room?.topic}>{room?.topic ?? "Room"}</h1>
          <span style={{ flex: 1 }} />
          {room && (
            <span
              className="pill pill-quiet room-cost"
              title={room.unpriced.length ? `No price known for ${room.unpriced.join(", ")}` : "What the room has spent"}
            >
              <Rolling value={dollars(room.dollars)} />
              {room.budget !== null && <span className="muted"> of ${room.budget.toFixed(2)}</span>}
              {room.unpriced.length > 0 && "+"}
            </span>
          )}
        </header>
        {room && (
          <div className="room-seats" role="group" aria-label="In the room" data-live={speaker !== null || undefined} style={floor ? colourOf(agents, floor) : undefined}>
            {agents.map((agent) => (
              <button
                key={agent.name}
                type="button"
                className="room-seat"
                style={colourOf(agents, agent.name)}
                data-floor={agent.name === floor || undefined}
                data-speaking={agent.name === speaker || undefined}
                title={`${agent.persona ? `${agent.name}: ${agent.persona}. ` : ""}${agent.model}. Press to ask ${agent.name}`}
                aria-label={`${agent.name}, ${agent.model}${agent.name === speaker ? ", speaking" : agent.name === next ? ", next" : ""}. Ask them`}
                onClick={() => mention(agent.name)}
              >
                {agent.name === speaker ? <ZMark size={12} mood={room.speaking?.text ? "write" : "think"} /> : <span className="room-dot" aria-hidden="true" />}
                <span className="room-seat-name">{agent.name}</span>
                <span className="room-seat-model mono">{agent.model.split("/").at(-1)}</span>
                {agent.name === next && agent.name !== speaker && !hand && <span className="room-next">next</span>}
              </button>
            ))}
            <span className="room-seat room-you" data-hand={hand !== null || undefined} style={{ "--speaker": "var(--accent)" } as CSSProperties}>
              {hand ? <Hand size={12} aria-hidden="true" /> : <span className="room-dot" aria-hidden="true" />}
              <span className="room-seat-name">You</span>
              {hand && <span className="room-next">next</span>}
            </span>
          </div>
        )}

        <div className="room-talk">
          <div className="session-scroll" ref={scroller}>
            <div className="session-column" ref={content}>
              {room && said.length === 0 && (
                <div className="room-quiet">
                  <p className="room-quiet-topic">{room.topic}</p>
                  <p className="muted">Nobody has spoken yet. {next} goes first.</p>
                  <button className="button button-primary" onClick={() => send({ type: "continue", turns })} disabled={!live} title={live ? undefined : "Connecting to the room"}>
                    <StepForward size={14} aria-hidden="true" /> Start them off
                  </button>
                </div>
              )}
              {/* A reply keeps its key when it's done, so it becomes the line it was all along. */}
              {said.map((line, index) => (
                <RoomLineView
                  key={index}
                  line={line}
                  agents={agents}
                  before={said[index - 1]?.speaker ?? null}
                  asked={askedBy(agents, said, index)}
                  live={index === lines}
                  arriving={settled}
                />
              ))}
              {state.stopped && !hand && !running && (
                <div className={state.byHand ? "room-stopped muted small" : "notice notice-warn"} role="status">
                  {state.stopped}
                </div>
              )}
            </div>
          </div>
          <button className="jump-latest" data-shown={!atEnd || undefined} onClick={toEnd} tabIndex={atEnd ? -1 : 0} aria-hidden={atEnd}>
            <ArrowDown size={13} aria-hidden="true" /> Latest
          </button>
        </div>

        <div className="composer glass">
          {connection === "closed" && (
            <div className="notice notice-bad" role="alert">
              {closedWhy}
            </div>
          )}
          {state.problem && (
            <div className="notice notice-warn" role="alert">
              {state.problem}
            </div>
          )}
          {hand && (
            <div className="queued-item room-hand" role="status">
              <Hand size={13} aria-hidden="true" />
              <span className="queued-text">{hand.text}</span>
              <span className="muted small">{speaker && !hand.stopping ? `after ${speaker}` : "now"}</span>
              <button
                className="button button-quiet icon-button"
                aria-label="Don't say it"
                title="Take it back"
                disabled={hand.stopping}
                onClick={() => {
                  setDraft((was) => was || hand.text);
                  setHand(null);
                  box.current?.focus();
                }}
              >
                <X size={13} aria-hidden="true" />
              </button>
            </div>
          )}
          {suggestions.length > 0 && (
            <div className="row room-mentions" role="group" aria-label="Who to ask">
              {suggestions.map((name, i) => (
                <button key={name} className="chip room-mention" style={colourOf(agents, name)} onClick={() => mention(name)}>
                  <span className="room-dot" aria-hidden="true" />
                  {name}
                  {i === 0 && <kbd className="kbd">Tab</kbd>}
                </button>
              ))}
            </div>
          )}
          <div className="composer-field" data-running={speaker !== null || undefined} style={speaker ? colourOf(agents, speaker) : undefined}>
            <textarea
              ref={box}
              className="textarea"
              rows={2}
              placeholder={running ? "Say something: it goes in when they've finished." : "Say something to the room. @Name picks who answers."}
              aria-label="Message to the room"
              value={draft}
              onChange={(e) => setDraft(e.target.value)}
              onKeyDown={(e) => {
                if (e.nativeEvent.isComposing) return;
                if (e.key === "Tab" && !e.shiftKey && suggestions[0]) {
                  e.preventDefault();
                  mention(suggestions[0]);
                } else if (e.key === "Enter" && !e.shiftKey) {
                  e.preventDefault();
                  say();
                }
              }}
              disabled={connection === "closed"}
            />
            <div className="composer-foot">
              <span className="muted small room-state" role="status">
                {connection === "closed" ? (
                  "Closed"
                ) : !live ? (
                  <>
                    <ZMark size={12} /> Connecting
                  </>
                ) : speaker ? (
                  <>
                    <strong style={colourOf(agents, speaker)}>{speaker}</strong> has the floor
                  </>
                ) : (
                  <>
                    <strong style={next ? colourOf(agents, next) : undefined}>{next}</strong> speaks next
                  </>
                )}
              </span>
              <span className="row room-controls">
                {!running && <Turns value={turns} onChange={setTurns} label="Turns they take before they stop" />}
                {running ? (
                  <button className="button button-danger stop-button" onClick={() => send({ type: "stop" })} disabled={!live}>
                    <Square size={14} aria-hidden="true" />
                    Stop
                  </button>
                ) : (
                  // With nothing typed, letting them carry on is the thing to do, so it leads.
                  <button
                    className={`button ${holding || lines === 0 ? "" : "button-primary"}`}
                    onClick={() => send({ type: "continue", turns })}
                    disabled={!live}
                    title={live ? `Let them talk for ${turns === 1 ? "one more turn" : `${turns} more turns`}` : "Connecting to the room"}
                  >
                    <StepForward size={14} aria-hidden="true" />
                    Continue
                  </button>
                )}
                {(!running || holding) && (
                  <button
                    className={`button icon-button ${holding ? "button-primary" : ""}`}
                    onClick={say}
                    disabled={!live || !holding || hand !== null}
                    aria-label={running ? "Say it when they've finished" : "Send"}
                    title={!live ? "Connecting to the room" : !holding ? "Write something first" : hand ? "You already have something waiting" : running ? "Say it when they've finished" : "Send"}
                  >
                    {running ? <Hand size={15} aria-hidden="true" /> : <ArrowUp size={16} aria-hidden="true" />}
                  </button>
                )}
              </span>
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}

function RoomLineView({
  line,
  agents,
  before,
  asked,
  live,
  arriving,
}: {
  line: RoomLine;
  agents: RoomAgent[];
  /** Who spoke before: the floor passes down the edge from their colour to this one's. */
  before: string | null;
  /** Who asked for this by name, if anyone did. */
  asked: string | null;
  live: boolean;
  arriving: boolean;
}) {
  if (line.speaker === USER) {
    return (
      <Enter live={arriving}>
        <div className="prompt-row room-yours">
          <div className="prompt">{line.text}</div>
        </div>
      </Enter>
    );
  }
  const from = before === null || before === USER ? null : hueOf(agents, before);
  return (
    <Enter live={arriving}>
      <div
        className="room-line"
        data-live={live || undefined}
        data-from={before === null ? undefined : from === null ? "you" : "agent"}
        style={{ ...colourOf(agents, line.speaker), "--from-hue": from ?? 0 } as CSSProperties}
      >
        <div className="room-speaker">
          <span className="room-name">{line.speaker}</span>
          {asked && <span className="room-asked small">{asked === USER ? "you asked" : `${asked} asked`}</span>}
          <span className="mono muted small room-line-model">{line.model}</span>
          {line.dollars !== null && <span className="muted small room-line-cost">{dollars(line.dollars)}</span>}
          {line.cut && (
            <span className="pill pill-quiet" title="Stopped partway through">
              cut off
            </span>
          )}
        </div>
        {line.text ? (
          <Reply text={line.text} streaming={live} />
        ) : (
          <p className="room-thinking small">
            <ZMark size={14} /> <span className="shimmer">Thinking</span>
          </p>
        )}
      </div>
    </Enter>
  );
}
