"use client";

import {
  ArrowLeft,
  ArrowLeftRight,
  ChevronDown,
  Clock,
  ExternalLink,
  Flag,
  FolderOpen,
  RotateCw,
  Square,
  Trophy,
  X,
} from "lucide-react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import {
  memo,
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
  useSyncExternalStore,
  type CSSProperties,
  type ReactNode,
  type RefObject,
} from "react";
import {
  api,
  sessionSocket,
  type AgentChoice,
  type DemoInfo,
  type Mode,
  type RaceLane,
  type RaceStatus,
  type SessionList,
  type SessionStatus,
} from "@/lib/api";
import { buildTurns, pendingQuestion, waitingCalls, type RawEvent } from "@/lib/events";
import { dollars, plural } from "@/lib/format";
import { modelName } from "@/lib/handoff";
import { leaf, tilde } from "@/lib/home";
import { useIsMac } from "@/lib/platform";
import {
  ago,
  checkState,
  firstAcross,
  LETTERS,
  laneState,
  leader,
  NO_RUN,
  readBudget,
  runOf,
  shares,
  sideLabel,
  STATE_LABELS,
  trackSpan,
  verdict,
  waited,
  type LaneState,
  type Run,
} from "@/lib/race";
import { usePrefs } from "@/lib/usePrefs";
import { elapsed, moodOf, phaseOf, type Mood } from "@/lib/working";
import { AskBar, Conversation, type Answer } from "./Conversation";
import { Arrived, Burst, Rolling } from "./Impact";
import { ModelPicker } from "./ModelPicker";
import { TokenMissing, useApi, useHasToken } from "./useApi";
import { ZMark } from "./Working";

const RECONNECT_MS = 1_000;
const REFRESH_MS = 2_500;
const MODES: { id: Mode; label: string; about: string }[] = [
  { id: "read-only", label: "Read-only", about: "Reads and searches; changes nothing" },
  { id: "ask", label: "Ask", about: "Asks before each edit or command" },
  { id: "auto", label: "Auto", about: "Edits and local commands run without asking" },
];

/** /race/: give one task to two models, or, with ?id=, watch them side by side. */
export function RaceView() {
  const id = useSearchParams().get("id");
  const hasToken = useHasToken();
  if (hasToken === false) {
    return (
      <main className="page">
        <h1>Races</h1>
        <TokenMissing />
      </main>
    );
  }
  if (hasToken === null) return null;
  return id ? <RaceWatch key={id} id={id} /> : <RaceSetup />;
}

const messageOf = (error: unknown) => (error instanceof Error ? error.message : String(error));

/** A form's main button. Pressed before the form is ready it says what's missing, shakes its
 * head and puts the cursor there, where a greyed-out button would leave you to guess. */
export function ReadyButton({ need, field, busy, children }: { need: string | null; field?: string; busy: string | null; children: ReactNode }) {
  const [asked, setAsked] = useState(0);
  useEffect(() => {
    if (!asked) return;
    const timer = setTimeout(() => setAsked(0), 2200);
    return () => clearTimeout(timer);
  }, [asked]);
  const missing = need && !busy;
  return (
    <button
      className={`button ready-button ${missing ? "not-ready" : "button-primary"}`}
      disabled={Boolean(busy)}
      data-asked={missing && asked ? asked % 2 : undefined}
      title={missing ? need : undefined}
      onClick={(e) => {
        if (!missing) return;
        e.preventDefault();
        setAsked((n) => n + 1);
        if (field) document.getElementById(field)?.focus();
      }}
    >
      {busy ? (
        <>
          <ZMark size={14} mood="run" /> {busy}
        </>
      ) : missing && asked ? (
        <span role="status">{need}</span>
      ) : (
        children
      )}
    </button>
  );
}

/** Keeps a scrolling box at its end as what's in it grows, unless the reader scrolled up.
 * It watches the content's size, since a reply goes on typing after its last word arrived. */
export function useFollow(box: RefObject<HTMLElement | null>, content: RefObject<HTMLElement | null>) {
  const pinned = useRef(true);
  const [atEnd, setAtEnd] = useState(true);
  useEffect(() => {
    const [outer, inner] = [box.current, content.current];
    if (!outer || !inner) return;
    const follow = () => {
      if (pinned.current) outer.scrollTop = outer.scrollHeight;
      else setAtEnd(outer.scrollHeight - outer.scrollTop - outer.clientHeight < 60);
    };
    const onScroll = () => {
      pinned.current = outer.scrollHeight - outer.scrollTop - outer.clientHeight < 60;
      setAtEnd(pinned.current);
    };
    const sizes = new ResizeObserver(follow);
    sizes.observe(inner);
    sizes.observe(outer);
    outer.addEventListener("scroll", onScroll, { passive: true });
    return () => {
      sizes.disconnect();
      outer.removeEventListener("scroll", onScroll);
    };
  }, [box, content]);
  const toEnd = () => {
    pinned.current = true;
    setAtEnd(true);
    box.current?.scrollTo({ top: box.current.scrollHeight });
  };
  return { atEnd, toEnd };
}

/** Whether there's room for only one side's conversation at a time (as rooms.css has it). */
const NARROW = "(max-width: 900px)";
function useNarrow(): boolean {
  return useSyncExternalStore(
    (onChange) => {
      const query = window.matchMedia(NARROW);
      query.addEventListener("change", onChange);
      return () => query.removeEventListener("change", onChange);
    },
    () => window.matchMedia(NARROW).matches,
    () => false,
  );
}

// -- starting one

const TASKS = ["Find a bug and fix it", "Add a test for the riskiest function", "Explain how this project is put together"];
const CHECKS = ["pytest -q", "npm test", "cargo test", "go test ./..."];

function RaceSetup() {
  const router = useRouter();
  const mac = useIsMac();
  const prefs = usePrefs();
  const { data: sessions } = useApi<SessionList>("/api/sessions");
  const { data: demo } = useApi<DemoInfo>("/api/demo");
  const { data: listed } = useApi<{ races: RaceStatus[] }>("/api/races");
  const [task, setTask] = useState("");
  const [workspace, setWorkspace] = useState("");
  const [chosenMode, setMode] = useState<Mode | null>(null);
  const mode: Mode = chosenMode ?? prefs.newMode;
  const [picked, setPicked] = useState<[string | null, string | null]>([null, null]);
  const [chosenAgents, setAgents] = useState<[string, string]>(["", ""]); // "" for no agent type
  const [swaps, setSwaps] = useState(0);
  const [check, setCheck] = useState("");
  const [budget, setBudget] = useState("5");
  const { data: choices } = useApi<{ agents: AgentChoice[] }>(
    `/api/agents?workspace=${encodeURIComponent(workspace.trim())}`,
  );
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const [now] = useState(() => Date.now());
  const form = useRef<HTMLFormElement | null>(null);

  const base = prefs.newModel || demo?.model || "claude-sonnet-5-5";
  const models: [string, string] = [
    picked[0] ?? base,
    picked[1] ?? (base === "claude-opus-5-5" ? "claude-sonnet-5-5" : "claude-opus-5-5"),
  ];
  // An agent type belongs to a folder: one the new folder doesn't have is no choice at all.
  const known = (name: string) => (!choices || choices.agents.some((a) => a.name === name) ? name : "");
  const agents: [string, string] = [known(chosenAgents[0]), known(chosenAgents[1])];
  const same = models[0] === models[1] && agents[0] === agents[1];
  const cap = readBudget(budget);
  const need = !task.trim()
    ? { why: "Give them a task", field: "race-task" }
    : !workspace.trim()
      ? { why: "Choose a folder", field: "race-folder" }
      : Number.isNaN(cap)
        ? { why: "The budget isn't an amount", field: "race-budget" }
        : null;

  const folders = useMemo(() => {
    const seen = new Set<string>();
    for (const s of sessions?.saved ?? []) {
      if (s.chat || s.workspace.includes("zwans-demo-") || s.workspace.includes("/races/")) continue;
      seen.add(s.workspace);
    }
    return [...seen].slice(0, 8);
  }, [sessions]);

  const swap = () => {
    setPicked([models[1], models[0]]);
    setAgents([agents[1], agents[0]]);
    setSwaps((n) => n + 1);
  };

  const start = async (event: React.FormEvent) => {
    event.preventDefault();
    if (need || busy) return;
    setBusy(true);
    setProblem(null);
    try {
      const race = await api<RaceStatus>("/api/races", {
        method: "POST",
        body: JSON.stringify({
          workspace: workspace.trim(),
          prompt: task,
          models,
          agents: agents.map((name) => name || null),
          check: check.trim(),
          mode,
          budget: cap,
        }),
      });
      router.push(`/race/?id=${encodeURIComponent(race.id)}`);
    } catch (error) {
      setProblem(messageOf(error));
      setBusy(false);
    }
  };

  return (
    <main className="page">
      <form ref={form} className="panel glass home-start race-start" onSubmit={start}>
        <h1>
          <Flag size={20} aria-hidden="true" /> Race two models or agents
        </h1>
        <p className="muted">One task, two copies of your folder. Watch them side by side and keep the one you like.</p>
        <textarea
          id="race-task"
          className="textarea home-task"
          placeholder="The task, as you'd give it to one model."
          aria-label="Task"
          value={task}
          rows={3}
          onChange={(e) => setTask(e.target.value)}
          onKeyDown={(e) => {
            // By way of the button, so it can say what's missing.
            if (e.key === "Enter" && (e.metaKey || e.ctrlKey)) form.current?.querySelector<HTMLElement>(".ready-button")?.click();
          }}
        />
        {!task && (
          <div className="start-ideas" role="group" aria-label="Tasks to start from">
            {TASKS.map((idea) => (
              <button
                key={idea}
                type="button"
                className="chip"
                onClick={() => {
                  setTask(idea);
                  document.getElementById("race-task")?.focus();
                }}
              >
                {idea}
              </button>
            ))}
          </div>
        )}
        <div className="row">
          <div className="folder-field">
            <FolderOpen size={15} aria-hidden="true" />
            <input
              id="race-folder"
              className="mono"
              placeholder="/path/to/project"
              aria-label="Folder to race in"
              value={workspace}
              onChange={(e) => setWorkspace(e.target.value)}
              list="race-folders"
              autoComplete="off"
              spellCheck={false}
            />
          </div>
          <div className="segmented" role="radiogroup" aria-label="Permission mode">
            {MODES.map((m) => (
              <button
                key={m.id}
                type="button"
                role="radio"
                aria-checked={mode === m.id}
                title={m.about}
                onClick={() => setMode(m.id)}
              >
                {m.label}
              </button>
            ))}
          </div>
        </div>
        {!workspace && folders.length > 0 && (
          <div className="start-ideas" role="group" aria-label="Folders you've worked in">
            {folders.slice(0, 4).map((path) => (
              <button key={path} type="button" className="chip" title={path} onClick={() => setWorkspace(path)}>
                {folders.some((other) => other !== path && leaf(other) === leaf(path)) ? path.split("/").filter(Boolean).slice(-2).join("/") : leaf(path)}
              </button>
            ))}
          </div>
        )}
        <div className="race-sides">
          {models.map((model, i) => (
            // Keyed by the swaps too, so both sides cross over when they change places.
            <div key={`${i}-${swaps}`} className="race-side" data-lane={i} data-swapped={swaps > 0 || undefined} style={{ order: i * 2 }}>
              <span className="race-letter" aria-hidden="true">
                {LETTERS[i]}
              </span>
              <ModelPicker
                model={model}
                onChoose={(name) => setPicked((p) => (i === 0 ? [name, p[1]] : [p[0], name]))}
                onError={setProblem}
              />
              <select
                className="select race-agent"
                value={agents[i]}
                aria-label={`Agent type for side ${LETTERS[i]}`}
                title={choices?.agents.find((a) => a.name === agents[i])?.description ?? "Works as no agent type"}
                onChange={(e) => {
                  const name = e.target.value;
                  setAgents(i === 0 ? [name, agents[1]] : [agents[0], name]);
                }}
              >
                <option value="">No agent</option>
                {(choices?.agents ?? []).map((agent) => (
                  <option key={agent.name} value={agent.name}>
                    {agent.name}
                    {agent.model ? ` (${modelName(agent.model)})` : ""}
                  </option>
                ))}
              </select>
            </div>
          ))}
          <button
            type="button"
            className="button icon-button race-swap"
            style={{ order: 1, "--turns": swaps } as CSSProperties}
            aria-label="Swap the sides"
            title="Swap the sides"
            onClick={swap}
          >
            <ArrowLeftRight size={14} aria-hidden="true" />
          </button>
        </div>
        {same && <p className="race-same muted small">Both sides are the same, so this shows how much one model varies.</p>}
        <details className="race-terms">
          <summary>
            <span>
              {check.trim() ? (
                <>
                  Judged by <code>{check.trim()}</code>
                </>
              ) : (
                "No check"
              )}
              <span className="race-terms-dot" aria-hidden="true">
                ·
              </span>
              <span data-bad={Number.isNaN(cap) || undefined}>
                {Number.isNaN(cap) ? "The budget isn't an amount" : cap ? `${dollars(cap)} between them` : "No cap on spending"}
              </span>
            </span>
            <ChevronDown size={14} aria-hidden="true" />
          </summary>
          <div className="race-terms-body">
            <label className="race-term">
              <span>Check</span>
              <input
                className="input mono"
                placeholder="pytest -q"
                aria-label="Check: a command run in each copy once its side finishes"
                value={check}
                spellCheck={false}
                onChange={(e) => setCheck(e.target.value)}
              />
            </label>
            {!check && (
              <div className="start-ideas" role="group" aria-label="Checks to start from">
                {CHECKS.map((command) => (
                  <button key={command} type="button" className="chip mono" onClick={() => setCheck(command)}>
                    {command}
                  </button>
                ))}
              </div>
            )}
            <p className="muted small">Runs in each copy once its side finishes. Exit code 0 passes.</p>
            <label className="race-term">
              <span>Budget</span>
              <span className="race-budget-field" data-bad={Number.isNaN(cap) || undefined}>
                $
                <input
                  id="race-budget"
                  className="mono"
                  inputMode="decimal"
                  value={budget}
                  onChange={(e) => setBudget(e.target.value)}
                  placeholder="none"
                  aria-invalid={Number.isNaN(cap) || undefined}
                  aria-label="Budget in dollars, between both sides. Blank for no cap"
                />
              </span>
            </label>
            <p className="muted small">Both stop once they&apos;ve spent it between them. Blank for no cap.</p>
          </div>
        </details>
        <div className="race-go">
          <span className="muted small">
            {MODES.find((m) => m.id === mode)?.about}. <kbd className="kbd">{mac ? "⌘↵" : "Ctrl+Enter"}</kbd> starts.
          </span>
          <ReadyButton
            need={need?.why ?? null}
            field={need?.field}
            busy={busy ? "Copying the folder…" : null}
          >
            <Flag size={14} aria-hidden="true" /> Start the race
          </ReadyButton>
        </div>
        <datalist id="race-folders">
          {folders.map((path) => (
            <option key={path} value={path} />
          ))}
        </datalist>
      </form>
      {problem && (
        <div className="notice notice-bad" role="alert">
          {problem}
        </div>
      )}

      <section className="panel glass race-earlier">
        <h2 style={{ marginTop: 0 }}>Earlier races</h2>
        {listed && listed.races.length === 0 && (
          <div className="race-none">
            <span className="race-none-track" aria-hidden="true">
              <i />
              <i />
            </span>
            <p className="muted">None yet. Each one stays here with what it cost and the side you kept.</p>
          </div>
        )}
        {listed?.races.map((race) => (
          <RaceRow key={race.id} race={race} now={now} />
        ))}
      </section>
    </main>
  );
}

function RaceRow({ race, now }: { race: RaceStatus; now: number }) {
  const running = race.lanes.some((lane) => lane.running);
  return (
    <Link href={`/race/?id=${encodeURIComponent(race.id)}`} className="race-row">
      <span className="race-row-prompt" title={race.prompt}>
        {running && <ZMark size={12} />}
        {race.prompt.split("\n")[0]}
      </span>
      <span className="race-row-sides">
        {race.lanes.map((lane, i) => {
          const judged = checkState(race.check, lane.checked);
          const isKept = race.kept === lane.session_id;
          return (
            <span
              key={lane.session_id}
              className="race-row-side"
              data-lane={i}
              data-kept={isKept || undefined}
              data-dropped={(race.kept && !isKept) || undefined}
              title={`${sideLabel(lane.model, lane.agent)}${isKept ? ", kept" : ""}${judged === "none" ? "" : `, ${CHECK_LABELS[judged].toLowerCase()}`}`}
            >
              <span className="race-letter">{isKept ? <Trophy size={12} aria-label={`${LETTERS[i]}, kept:`} /> : LETTERS[i]}</span>
              <span className="race-row-model">
                {modelName(lane.model)}
                {lane.agent ? ` as ${lane.agent}` : ""}
              </span>
            </span>
          );
        })}
      </span>
      <span className="race-row-meta muted small">
        {dollars(race.dollars)}
        <span>{ago(race.created_at, now)}</span>
      </span>
    </Link>
  );
}

// -- watching one

/** What a side's own conversation says of it, for the track above both. */
interface Report {
  run: Run;
  state: LaneState;
  mood: Mood;
  dollars: number;
}

const QUIET: Report = { run: NO_RUN, state: "starting", mood: "think", dollars: 0 };

function RaceWatch({ id }: { id: string }) {
  const [race, setRace] = useState<RaceStatus | null>(null);
  const [lost, setLost] = useState<string | null>(null); // why the last refresh failed
  const [problem, setProblem] = useState<string | null>(null);
  const [keeping, setKeeping] = useState<string | null>(null);
  const [kept, setKept] = useState<{ id: string; files: number } | null>(null); // kept while watching
  const [checking, setChecking] = useState(false);
  const narrow = useNarrow();
  const [chosen, setShown] = useState<number | null>(null);
  const shown = chosen ?? (narrow ? 0 : null); // the side given the room, or all of it
  const [reports, setReports] = useState<Record<string, Report>>({});
  const [now, setNow] = useState(() => Date.now());

  const refresh = useCallback(async () => {
    try {
      setRace(await api<RaceStatus>(`/api/races/${encodeURIComponent(id)}`));
      setLost(null);
    } catch (error) {
      setLost(messageOf(error));
    }
  }, [id]);

  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect
    void refresh();
    const timer = setInterval(() => void refresh(), REFRESH_MS);
    return () => clearInterval(timer);
  }, [refresh]);

  const report = useCallback((sessionId: string, said: Report) => {
    setReports((previous) => ({ ...previous, [sessionId]: said }));
  }, []);

  const sides = (race?.lanes ?? []).map((lane) => {
    const said = reports[lane.session_id] ?? QUIET;
    return {
      lane,
      ...said,
      check: checkState(race?.check, lane.checked),
      dollars: Math.max(said.dollars, lane.dollars),
    };
  });
  const underWay = sides.some((side) => side.run.start !== null && side.run.end === null);
  useEffect(() => {
    if (!underWay) return;
    const tick = () => setNow(Date.now());
    tick();
    const timer = setInterval(tick, 1000);
    return () => clearInterval(timer);
  }, [underWay]);

  const keep = useCallback(
    async (sessionId: string) => {
      setKeeping(sessionId);
      setProblem(null);
      try {
        const result = await api<{ kept: { status: string; path: string }[] }>(
          `/api/races/${encodeURIComponent(id)}/keep`,
          { method: "POST", body: JSON.stringify({ session_id: sessionId }) },
        );
        setKept({ id: sessionId, files: result.kept.length });
        await refresh();
      } catch (error) {
        setProblem(messageOf(error));
      } finally {
        setKeeping(null);
      }
    },
    [id, refresh],
  );

  const checkAgain = async () => {
    setChecking(true);
    setProblem(null);
    try {
      setRace(await api<RaceStatus>(`/api/races/${encodeURIComponent(id)}/check`, { method: "POST" }));
    } catch (error) {
      setProblem(messageOf(error));
    } finally {
      setChecking(false);
    }
  };

  if (!race) {
    return (
      <main className="page">
        {lost ? (
          <>
            <Link href="/race/" className="race-back">
              <ArrowLeft size={13} aria-hidden="true" /> Races
            </Link>
            <div className="notice notice-bad" role="alert">
              {lost}
            </div>
          </>
        ) : null}
      </main>
    );
  }
  const spent = sides.map((side) => side.dollars);
  const total = spent.reduce((sum, n) => sum + n, 0);
  const parts = shares(spent, race.budget);
  const over = race.budget != null && total >= race.budget;
  const said = verdict(sides);
  const keptAt = race.lanes.findIndex((lane) => lane.session_id === race.kept);
  const busySide = race.lanes.some((lane) => lane.running);
  const outcome =
    keptAt < 0
      ? said.text
      : kept?.id === race.kept
        ? kept.files
          ? `You kept ${LETTERS[keptAt]}: ${plural(kept.files, "file")} copied into ${leaf(race.workspace)}.`
          : `You kept ${LETTERS[keptAt]}. It had changed no files, so nothing was copied.`
        : `You kept ${LETTERS[keptAt]}. ${said.text}`;

  return (
    <main className="page page-wide race-page">
      <header className="race-head">
        <div className="race-title">
          <Link href="/race/" className="race-back">
            <ArrowLeft size={13} aria-hidden="true" /> Races
          </Link>
          <h1 title={race.prompt}>{race.prompt.split("\n")[0]}</h1>
          <span className="race-where muted small">
            <span className="mono" title={race.workspace}>
              {tilde(race.workspace)}
            </span>
            {race.check && (
              <span className="race-judge">
                judged by <code>{race.check}</code>
                <button
                  className="button button-quiet race-again"
                  onClick={() => void checkAgain()}
                  disabled={checking || busySide}
                  title={
                    checking
                      ? "The check is running"
                      : busySide
                        ? "Wait for both sides to finish"
                        : "Run the check again in both copies, as after you gave a side more turns"
                  }
                >
                  <RotateCw size={12} aria-hidden="true" data-spin={checking || undefined} /> {checking ? "Checking" : "Check again"}
                </button>
              </span>
            )}
          </span>
        </div>
        <div className="race-money" data-over={over || undefined}>
          <div className="race-money-text">
            <strong>
              <Rolling value={dollars(total)} />
            </strong>
            <span className="muted small">
              {race.budget != null ? ` of ${dollars(race.budget)} between them` : " between them, no cap"}
            </span>
          </div>
          <div className="race-money-bar" role="img" aria-label={`A spent ${dollars(spent[0])}, B spent ${dollars(spent[1])}`}>
            {parts.map((part, i) => (
              <span key={i} data-lane={i} style={{ width: `${part * 100}%` }} title={`${LETTERS[i]}: ${dollars(spent[i])}`} />
            ))}
          </div>
        </div>
      </header>
      <Track sides={sides} now={now} narrow={narrow} shown={shown} onShow={setShown} outcome={outcome} keptAt={keptAt} />
      {(problem ?? lost) && (
        <div className="notice notice-bad" role="alert">
          {problem ?? `Lost touch with the server: ${lost}`}
        </div>
      )}
      <div className="race-lanes" data-shown={shown ?? undefined} data-picked={keptAt >= 0 || undefined}>
        {race.lanes.map((lane, i) => (
          <LaneView
            key={lane.session_id}
            lane={lane}
            index={i}
            check={race.check}
            checking={checking}
            kept={race.kept}
            justKept={kept?.id === lane.session_id && race.kept === lane.session_id}
            keeping={keeping}
            favoured={said.lean === i && keptAt < 0}
            onKeep={keep}
            onReport={report}
          />
        ))}
      </div>
    </main>
  );
}

/**
 * Both sides on one clock: each a light running along its own rail, leaving a tick for every
 * tool call and a gap where it sat waiting for you, with a flag where it crossed. Being in
 * front is plain to see: the longer line took longer. Pressing a runner gives its
 * conversation more of the page, or all of it where there's room for only one.
 */
function Track({
  sides,
  now,
  narrow,
  shown,
  onShow,
  outcome,
  keptAt,
}: {
  sides: (Report & { lane: RaceLane; check: ReturnType<typeof checkState> })[];
  now: number;
  narrow: boolean;
  shown: number | null;
  onShow: (side: number | null) => void;
  outcome: string;
  keptAt: number;
}) {
  const starts = sides.flatMap(({ run }) => (run.start === null ? [] : [run.start]));
  const from = starts.length ? Math.min(...starts) : 0;
  const reach = ({ run }: Report) => (run.start === null ? 0 : Math.max(0, (run.end ?? now) - from));
  const running = sides.some(({ run }) => run.end === null);
  const span = trackSpan(Math.max(0, ...sides.map(reach)), running);
  const at = (time: number) => Math.min(1, Math.max(0, (time - from) / span));
  const first = firstAcross(sides.map((side) => side.run));
  const ahead = sides[0] && sides[1] && sides.every(({ run }) => run.end === null) ? leader(sides[0].run, sides[1].run) : null;
  // Set once both are seen running or one is: a race that was over when it was opened has
  // nothing left to celebrate, and until both have reported it can't be told from this.
  const [fresh, setFresh] = useState(false);
  if (!fresh && starts.length === sides.length && running) setFresh(true);

  return (
    <section className="race-track panel glass" aria-label="The race so far">
      {sides.map((side, i) => {
        const { run, state, lane } = side;
        const seconds = reach(side) / 1000;
        const held = waited(run, now) / 1000;
        const place = first === i ? "First. " : "";
        const facts = [elapsed(seconds), plural(run.steps.length, "step"), dollars(side.dollars)];
        return (
          <button
            key={lane.session_id}
            type="button"
            className="race-runner"
            data-lane={i}
            data-state={state}
            data-ahead={ahead === i || undefined}
            aria-pressed={shown === i}
            aria-label={`${LETTERS[i]}, ${modelName(lane.model)}: ${STATE_LABELS[state]}. ${place}${facts.join(", ")}`}
            title={narrow ? `Show ${LETTERS[i]}` : shown === i ? "Show both the same size" : `Give ${LETTERS[i]} more room`}
            onClick={() => onShow(shown === i && !narrow ? null : i)}
          >
            <span className="race-letter">{keptAt === i ? <Trophy size={12} aria-hidden="true" /> : LETTERS[i]}</span>
            <span className="race-rail" aria-hidden="true">
              <span className="race-rail-in">
                <span className="race-run" style={{ "--at": (seconds * 1000) / span } as CSSProperties} />
                {run.waits.map((wait) => (
                  <span
                    key={wait.from}
                    className="race-wait"
                    style={{ "--at": at(wait.from), "--long": at(wait.to ?? now) - at(wait.from) } as CSSProperties}
                  />
                ))}
                {run.steps.map((step, n) => (
                  <span key={n} className="race-tick" style={{ "--at": at(step) } as CSSProperties} />
                ))}
                {run.start !== null && (
                  <span className="race-runner-head" style={{ "--at": (seconds * 1000) / span } as CSSProperties}>
                    {run.end === null ? (
                      <ZMark size={13} mood={state === "waiting" ? "wait" : side.mood} />
                    ) : (
                      <span className="race-end burst-from" data-crossed={run.crossed || undefined} data-fresh={fresh || undefined}>
                        {run.crossed ? <Flag size={12} /> : <X size={12} />}
                        <Arrived.Provider value={fresh}>
                          <Burst when={first === i} />
                        </Arrived.Provider>
                      </span>
                    )}
                  </span>
                )}
              </span>
            </span>
            <span className="race-facts" aria-hidden="true">
              {first === i && <span className="race-first">1st</span>}
              {ahead === i && <span className="race-ahead">ahead</span>}
              {run.todo && run.end === null && (
                <span className="race-todo">
                  {run.todo.done}/{run.todo.total}
                </span>
              )}
              <span className="race-time" title={held >= 1 ? `${elapsed(held)} of it waiting for you` : undefined}>
                {run.start === null ? "" : elapsed(seconds)}
              </span>
              <span className="race-steps">{plural(run.steps.length, "step")}</span>
              <span className="race-cost">
                <Rolling value={dollars(side.dollars)} />
              </span>
            </span>
          </button>
        );
      })}
      {/* Keyed by what it says, so news slides in. */}
      <p className="race-outcome" role="status" data-kept={keptAt >= 0 || undefined}>
        <span key={outcome}>{outcome}</span>
      </p>
    </section>
  );
}

interface LaneProps {
  lane: RaceLane;
  index: number;
  check: string;
  checking: boolean;
  kept: string;
  /** Kept a moment ago, on this page: it's given its lap. */
  justKept: boolean;
  keeping: string | null;
  /** The race's own facts point to this side, so its button leads. */
  favoured: boolean;
  onKeep: (sessionId: string) => void;
  onReport: (sessionId: string, said: Report) => void;
}

const CHECK_LABELS = {
  pending: "Check runs when it finishes",
  passed: "Check passed",
  failed: "Check failed",
  "timed-out": "Check timed out",
} as const;

const LaneView = memo(function LaneView({ lane, index, check, checking, kept, justKept, keeping, favoured, onKeep, onReport }: LaneProps) {
  const id = lane.session_id;
  const letter = LETTERS[index] ?? "";
  const [events, setEvents] = useState<RawEvent[]>([]);
  const [status, setStatus] = useState<SessionStatus | null>(null);
  const [animate, setAnimate] = useState(false);
  const [link, setLink] = useState<"opening" | "open" | "gone">("opening");
  const [stopping, setStopping] = useState(false);
  const socket = useRef<WebSocket | null>(null);
  const scroller = useRef<HTMLDivElement | null>(null);
  const content = useRef<HTMLDivElement | null>(null);
  useFollow(scroller, content);

  useEffect(() => {
    let stopped = false;
    let reopened = false;
    let retry: ReturnType<typeof setTimeout> | undefined;
    let ws: WebSocket;
    const connect = () => {
      ws = sessionSocket(id);
      socket.current = ws;
      ws.onmessage = (message) => {
        const data = JSON.parse(String(message.data)) as RawEvent;
        setLink("open");
        if (data.type === "status") setStatus(data as unknown as SessionStatus);
        else if (data.type === "backlog") {
          setAnimate(false);
          setEvents((data.events as RawEvent[]) ?? []);
          requestAnimationFrame(() => requestAnimationFrame(() => setAnimate(true)));
        } else if (data.type !== "server_error") setEvents((previous) => [...previous, data]);
      };
      ws.onclose = (event) => {
        if (stopped) return;
        if (event.code === 4401) return setLink("gone");
        // After the server restarts, open the saved session again, once.
        if (event.code === 4404) {
          if (reopened) return setLink("gone");
          reopened = true;
          api(`/api/sessions/${encodeURIComponent(id)}/open`, { method: "POST" })
            .then(() => !stopped && connect())
            .catch(() => !stopped && setLink("gone"));
          return;
        }
        setLink("opening");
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

  const turns = useMemo(() => buildTurns(events), [events]);
  const running = status?.running ?? lane.running;
  const waiting = status ? status.waiting_for.length > 0 : lane.waiting;
  const state = laneState(running, waiting, events);
  const phase = phaseOf(turns);
  const mood = moodOf(phase);
  const isKept = kept === id;
  const judged = checkState(check, lane.checked);
  const answerable = running && link === "open";
  const asking = answerable ? waitingCalls(turns, status?.waiting_for) : [];
  const question = answerable && (!status || status.waiting_for.includes("question")) ? pendingQuestion(turns) : null;

  // Told to the track when something it draws has changed, not for every word that arrives.
  const run = useMemo(() => runOf(events), [events]);
  const dollarsSpent = status?.dollars ?? 0;
  const saying = JSON.stringify([run, state, mood, dollarsSpent]);
  useEffect(() => {
    const [run, state, mood, dollars] = JSON.parse(saying) as [Run, LaneState, Mood, number];
    onReport(id, { run, state, mood, dollars });
  }, [id, saying, onReport]);

  const send = useCallback((message: Record<string, unknown>) => {
    if (socket.current?.readyState === WebSocket.OPEN) socket.current.send(JSON.stringify(message));
  }, []);
  const answer = useCallback((callId: string, value: Answer) => send({ type: "approve", call_id: callId, answer: value }), [send]);
  if (stopping && !running) setStopping(false);

  return (
    <section
      className="race-lane panel glass"
      data-lane={index}
      data-state={state}
      data-kept={isKept || undefined}
      data-won={justKept || undefined}
      aria-label={`Side ${letter}`}
    >
      <header className="race-lane-head">
        <span className="race-letter" aria-hidden="true">
          {letter}
        </span>
        <span className="race-lane-model" title={status?.model ?? lane.model}>
          {modelName(status?.model ?? lane.model)}
        </span>
        {lane.agent && (
          <span className="race-agent-tag small" title="The agent type this side works as">
            as {lane.agent}
          </span>
        )}
        <span className="race-state" data-state={state}>
          {state === "working" ? <ZMark size={12} mood={mood} /> : <i aria-hidden="true" />}
          <span key={state === "working" ? phase.verb : state} className="race-state-word" title={state === "working" ? phase.detail || undefined : undefined}>
            {state === "working" ? phase.verb : STATE_LABELS[state]}
          </span>
        </span>
        <Link
          href={`/session/?id=${encodeURIComponent(id)}`}
          className="button button-quiet race-open"
          aria-label={`Open ${letter} as a session`}
          title="Open it as a session"
        >
          <ExternalLink size={13} aria-hidden="true" />
        </Link>
      </header>
      {/* The keyboard can scroll it too. */}
      <div className="race-lane-body" ref={scroller} tabIndex={0} role="region" aria-label={`What ${letter} is doing`}>
        <div ref={content}>
          {turns.length > 0 ? (
            <Conversation turns={turns} onAnswer={answer} streaming={running} animate={animate} />
          ) : link === "gone" ? (
            <p className="muted">This side&apos;s session can&apos;t be opened any more.</p>
          ) : (
            <p className="race-starting muted">
              <ZMark size={14} /> Getting ready
            </p>
          )}
        </div>
      </div>
      {(asking.length > 0 || question) && (
        <div className="race-lane-ask">
          {asking.map((call) => (
            <AskBar key={call.id} call={call} onAnswer={answer} />
          ))}
          {question && asking.length === 0 && (
            <LaneQuestion key={question.question} question={question} letter={letter} onAnswer={(text) => send({ type: "answer", text })} />
          )}
        </div>
      )}
      <footer className="race-lane-foot">
        {check && <CheckTag key={lane.checked?.at ?? "none"} lane={lane} state={judged} running={running} checking={checking} />}
        {running ? (
          <button
            className="button button-quiet race-stop"
            disabled={stopping || link !== "open"}
            title={link === "open" ? `Stop ${letter}. The other side carries on` : "Connecting to it"}
            onClick={() => {
              setStopping(true);
              send({ type: "interrupt" });
            }}
          >
            <Square size={12} aria-hidden="true" /> {stopping ? "Stopping…" : `Stop ${letter}`}
          </button>
        ) : isKept ? (
          <span className="race-kept-tag">
            <span className="burst-from">
              <Trophy size={13} aria-hidden="true" />
              <Arrived.Provider value={justKept}>
                <Burst when={justKept} />
              </Arrived.Provider>
            </span>
            Kept: its changes are in your folder
          </span>
        ) : (
          <button
            className={`button race-keep ${favoured ? "button-primary" : ""}`}
            onClick={() => onKeep(id)}
            disabled={keeping !== null || turns.length === 0}
            title={
              keeping !== null
                ? "Copying the files"
                : turns.length === 0
                  ? "It hasn't done anything to keep"
                  : `Copy what ${letter} changed into your folder`
            }
          >
            {keeping === id ? <ZMark size={13} mood="write" /> : <Trophy size={13} aria-hidden="true" />}
            {keeping === id ? "Copying…" : kept ? `Keep ${letter} instead` : `Keep ${letter}`}
          </button>
        )}
      </footer>
    </section>
  );
});

/** The model's own question, answered here: a side has no message box of its own. */
function LaneQuestion({
  question,
  letter,
  onAnswer,
}: {
  question: { question: string; options: string[] };
  letter: string;
  onAnswer: (text: string) => void;
}) {
  const [typed, setTyped] = useState("");
  const [answered, setAnswered] = useState(false); // it takes one answer, and is gone once that's heard
  const reply = (text: string) => {
    setAnswered(true);
    onAnswer(text);
  };
  return (
    <form
      className="ask"
      aria-label={`Question from ${letter}`}
      onSubmit={(e) => {
        e.preventDefault();
        if (typed.trim() && !answered) reply(typed.trim());
      }}
    >
      <div className="ask-reason">{question.question}</div>
      <div className="row">
        {question.options.map((option) => (
          <button key={option} type="button" className="button" disabled={answered} onClick={() => reply(option)}>
            {option}
          </button>
        ))}
        <input
          className="input race-answer"
          placeholder={question.options.length ? "Or type your own answer" : "Type your answer"}
          aria-label={`Your answer to ${letter}`}
          value={typed}
          disabled={answered}
          onChange={(e) => setTyped(e.target.value)}
        />
        <button className="button button-primary" disabled={answered || !typed.trim()} title={answered || typed.trim() ? undefined : "Type an answer first"}>
          {answered ? "Sent" : "Answer"}
        </button>
      </div>
    </form>
  );
}

/** What the check said of a side, which opens to the end of what it printed. */
function CheckTag({ lane, state, running, checking }: { lane: RaceLane; state: ReturnType<typeof checkState>; running: boolean; checking: boolean }) {
  if (state === "none") return null;
  // It runs by itself once the side ends, unless the server restarted before it could.
  const now = checking || (state === "pending" && !running && lane.live);
  const icon = now ? (
    <ZMark size={12} mood="run" />
  ) : state === "passed" ? (
    <svg className="race-pass" width={13} height={13} viewBox="0 0 24 24" aria-hidden="true">
      <path d="M5 12.5 10 17.5 19 7" pathLength={100} />
    </svg>
  ) : state === "pending" ? (
    <Clock size={12} aria-hidden="true" />
  ) : (
    <X size={12} aria-hidden="true" />
  );
  const words = now ? "Checking…" : state === "pending" ? (running ? CHECK_LABELS.pending : "Not checked") : CHECK_LABELS[state];
  const tag = (
    <span className="race-check-tag small" data-state={now ? "pending" : state}>
      {icon}
      {words}
      {!now && state === "failed" && lane.checked ? ` (exit ${lane.checked.exit_code})` : ""}
    </span>
  );
  const output = lane.checked?.output.trim();
  if (!output || now) return <span className="race-check-fold">{tag}</span>;
  return (
    <details className="race-check-fold">
      <summary title="What the check printed">
        {tag}
        <ChevronDown size={13} aria-hidden="true" />
      </summary>
      <pre tabIndex={0}>{output}</pre>
    </details>
  );
}
