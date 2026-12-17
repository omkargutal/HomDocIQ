"use client";

import { useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";
import {
  ACTIVE, api, ApiError, Catalog, Doc, Edge, FlowNode, GROUP_COLORS, GROUPS, hasEdge, LocalSource, OneDriveStatus,
  OneDriveZip, Problem, Run, Settings, SOURCES, STAGES, STATUS_TEXT, Step, stepTitle,
} from "./lib";
import { Icon, NumberField, Select, STEP_ICON, Switch } from "./ui";

export const STEP_MIME = "application/x-homdociq-step";
const NODE_MIME = "application/x-homdociq-node";

function Badge({ step, type, large }: { step: Step; type: string; large?: boolean }) {
  const cloudLarge = type === "onedrive" && large;
  const c = GROUP_COLORS[step.group];
  return (
    <span
      className={`badge${large ? " badge-lg" : ""}${cloudLarge ? " badge-cloud" : ""}`}
      style={cloudLarge ? undefined : { background: c.tint, color: c.ink }}
      aria-hidden="true"
    >
      <Icon name={STEP_ICON[type] ?? "text"} size={large ? 22 : 17} />
    </span>
  );
}

// ---------- step list ----------

export function Palette(props: {
  catalog: Catalog;
  nodes: FlowNode[];
  insertAt: number | null;
  onPick: (type: string) => void;
}) {
  const used = new Set(props.nodes.map((n) => n.type));
  return (
    <aside className="palette" aria-label="Steps you can add">
      <div>
        <h2>Step library</h2>
        <p className="muted small">
          {props.insertAt !== null
            ? "Pick a step to add at the + you chose."
            : "Drag a step into the flow, or click it to add it. Click a + in the flow first to choose the spot."}
        </p>
      </div>
      {GROUPS.map((group) => (
        <div key={group} className="palette-group">
          <div className="eyebrow">{group}</div>
          {Object.entries(props.catalog.steps)
            .filter(([, s]) => s.group === group)
            .map(([type, step]) => {
              const inFlow = used.has(type);
              const state = inFlow ? "In the flow" : SOURCES.includes(type) ? "Click to switch to this source" : "Click or drag to add";
              return (
                <button
                  key={type}
                  className={`palette-item${inFlow ? " in-flow" : ""}`}
                  onClick={() => props.onPick(type)}
                  draggable
                  onDragStart={(e) => {
                    e.dataTransfer.setData(STEP_MIME, type);
                    e.dataTransfer.effectAllowed = "copyMove";
                  }}
                  aria-label={inFlow ? `${step.title}, in the flow. Show its settings` : `Add ${step.title}`}
                >
                  <Badge step={step} type={type} />
                  <span className="grow">
                    <span className="strong">{step.title}</span>
                    <span className="muted tiny">{state}</span>
                  </span>
                  {inFlow ? <Icon name="check" size={15} className="in-flow-mark" /> : <Icon name="grip" size={15} className="grip" />}
                </button>
              );
            })}
        </div>
      ))}
    </aside>
  );
}

// ---------- the flow ----------

type NodeState = { label: string; tone: "idle" | "wait" | "run" | "done" | "stop" | "fail"; progress?: number };

function nodeState(step: Step, run: Run | null): NodeState {
  if (!run) return { label: "Ready", tone: "idle" };
  const mine = STAGES[step.stage];
  const at = run.stage ? STAGES[run.stage] : -1;
  if (run.status === "completed") return { label: "Done", tone: "done" };
  if (run.status === "queued") return { label: "Waiting", tone: "wait" };
  if (mine < at) return { label: "Done", tone: "done" };
  if (mine > at) return { label: run.status === "running" || run.status === "stopping" ? "Waiting" : "Not run", tone: "wait" };
  const count =
    step.stage === "read" ? `${run.read_done} files` : step.stage === "ai" ? `${run.ai_done} / ${run.ai_total}` : "Writing";
  const progress = step.stage === "ai" && run.ai_total ? run.ai_done / run.ai_total : undefined;
  if (run.status === "failed") return { label: "Failed", tone: "fail", progress };
  if (run.status === "stopped") return { label: "Stopped", tone: "stop", progress };
  if (run.status === "stopping") return { label: "Stopping", tone: "stop", progress };
  return { label: count, tone: "run", progress };
}

function subtitle(step: Step, s: Settings): string {
  if (typeof s.path === "string") return s.path.replace(/^onedrive:\/?/, "OneDrive: ") || "Choose a source";
  if (typeof s.file_name === "string") return s.file_name;
  if (typeof s.provider === "string") return step.fields.find((f) => f.key === "provider")?.options?.find((o) => o.value === s.provider)?.label ?? "";
  if (typeof s.engine === "string") return `${s.engine === "paddle" ? "PaddleOCR" : "Tesseract"}${s.fallback && s.engine === "paddle" ? ", Tesseract backup" : ""}`;
  if (typeof s.max_pages === "number") return `Up to ${s.max_pages} pages per PDF`;
  return step.help;
}

type Box = { x: number; y: number; w: number; h: number };
type Link = { from: string; x: number; y: number; dragging: boolean };
const ARC = 88; // how far below the steps a connection between steps that are not side by side runs

function wirePath(a: Box, b: Box, sideBySide: boolean): { d: string; mx: number; my: number } {
  const x1 = a.x + a.w, y1 = a.y + a.h / 2, x2 = b.x, y2 = b.y + b.h / 2;
  if (sideBySide) return { d: `M${x1},${y1} L${x2 - 9},${y2}`, mx: (x1 + x2) / 2, my: y1 };
  const dip = Math.max(a.y + a.h, b.y + b.h) + ARC - Math.max(y1, y2);
  const c1x = x1 + 48, c2x = x2 - 48;
  return {
    d: `M${x1},${y1} C${c1x},${y1 + dip} ${c2x},${y2 + dip} ${x2 - 9},${y2}`,
    mx: (x1 + 3 * c1x + 3 * c2x + x2) / 8,
    my: (y1 + y2) / 2 + 0.75 * dip,
  };
}

export function FlowCanvas(props: {
  catalog: Catalog;
  nodes: FlowNode[];
  edges: Edge[];
  selected: string | null;
  insertAt: number | null;
  run: Run | null;
  marks: Record<string, string[]>;
  missing: { source: boolean; report: boolean };
  onSelect: (id: string) => void;
  onInsertAt: (slot: number | null) => void;
  onMove: (id: string, slot: number) => void;
  onDropStep: (type: string, slot: number) => void;
  onConnect: (from: string, to: string) => void;
  onDisconnect: (from: string, to: string) => void;
  onRemove: (id: string) => void;
  onAdd: (type: string) => void;
}) {
  const { catalog, nodes, edges } = props;
  const track = useRef<HTMLDivElement>(null);
  const boxesRef = useRef<Record<string, HTMLDivElement | null>>({});
  const [boxes, setBoxes] = useState<Record<string, Box>>({});
  const [size, setSize] = useState({ w: 0, h: 0 });
  const [dropSlot, setDropSlot] = useState<number | null>(null);
  const [dragId, setDragId] = useState<string | null>(null);
  const [link, setLink] = useState<Link | null>(null);
  const linkRef = useRef<Link | null>(null);
  linkRef.current = link;
  const press = useRef<{ from: string; x: number; y: number } | null>(null);
  const skipClick = useRef(false);
  const [tick, setTick] = useState(0);

  // Measure where each step is drawn, so the connections can be drawn between them.
  useLayoutEffect(() => {
    const next: Record<string, Box> = {};
    for (const n of nodes) {
      const el = boxesRef.current[n.id];
      if (el) next[n.id] = { x: el.offsetLeft, y: el.offsetTop, w: el.offsetWidth, h: el.offsetHeight };
    }
    if (JSON.stringify(next) !== JSON.stringify(boxes)) setBoxes(next);
    const t = track.current;
    if (t && (t.scrollWidth !== size.w || t.scrollHeight !== size.h)) setSize({ w: t.scrollWidth, h: t.scrollHeight });
  });
  useEffect(() => {
    if (!track.current) return;
    const ro = new ResizeObserver(() => setTick((x) => x + 1));
    ro.observe(track.current);
    return () => ro.disconnect();
  }, []);
  void tick;

  const local = useCallback((cx: number, cy: number) => {
    const r = track.current!.getBoundingClientRect();
    return { x: cx - r.left, y: cy - r.top };
  }, []);

  // Connecting: drag from a step's right dot to another step, or click the dot and then click a step.
  useEffect(() => {
    function move(e: PointerEvent) {
      const p = press.current;
      if (p && !linkRef.current?.dragging && Math.hypot(e.clientX - p.x, e.clientY - p.y) > 5) {
        setLink({ from: p.from, ...local(e.clientX, e.clientY), dragging: true });
      } else if (linkRef.current) {
        setLink({ ...linkRef.current, ...local(e.clientX, e.clientY) });
      }
    }
    function up(e: PointerEvent) {
      const p = press.current;
      press.current = null;
      const l = linkRef.current;
      if (!p || !l?.dragging) return;
      skipClick.current = true;
      const target = (document.elementFromPoint(e.clientX, e.clientY) as HTMLElement | null)?.closest<HTMLElement>("[data-node-id]");
      const to = target?.dataset.nodeId;
      if (to && to !== l.from) props.onConnect(l.from, to);
      setLink(null);
    }
    function key(e: KeyboardEvent) {
      if (e.key === "Escape") {
        setLink(null);
        props.onInsertAt(null);
      }
    }
    window.addEventListener("pointermove", move);
    window.addEventListener("pointerup", up);
    window.addEventListener("keydown", key);
    return () => {
      window.removeEventListener("pointermove", move);
      window.removeEventListener("pointerup", up);
      window.removeEventListener("keydown", key);
    };
  }, [local, props]);

  function finishLink(to: string): boolean {
    const l = linkRef.current;
    if (!l) return false;
    if (to !== l.from) props.onConnect(l.from, to);
    setLink(null);
    return true;
  }

  // Dragging steps: find the slot (0..n) nearest the pointer.
  function slotAt(clientX: number): number {
    const { x } = local(clientX, 0);
    return nodes.filter((n) => boxes[n.id] && boxes[n.id].x + boxes[n.id].w / 2 < x).length;
  }
  function onDragOver(e: React.DragEvent) {
    const types = Array.from(e.dataTransfer.types);
    if (!types.includes(STEP_MIME) && !types.includes(NODE_MIME)) return;
    e.preventDefault();
    e.dataTransfer.dropEffect = types.includes(NODE_MIME) ? "move" : "copy";
    const s = slotAt(e.clientX);
    if (s !== dropSlot) setDropSlot(s);
  }
  function onDrop(e: React.DragEvent) {
    const slot = dropSlot ?? slotAt(e.clientX);
    setDropSlot(null);
    setDragId(null);
    const id = e.dataTransfer.getData(NODE_MIME);
    const type = e.dataTransfer.getData(STEP_MIME);
    if (!id && !type) return;
    e.preventDefault();
    if (id) props.onMove(id, slot);
    else props.onDropStep(type, slot);
  }

  const index = Object.fromEntries(nodes.map((n, i) => [n.id, i]));
  const states = Object.fromEntries(nodes.map((n) => [n.id, nodeState(catalog.steps[n.type], props.run)]));
  const lit = (id: string) => ["done", "run"].includes(states[id]?.tone);
  const linking = link !== null;
  const from = link ? nodes.find((n) => n.id === link.from) : undefined;

  function plus(slot: number, where: string) {
    return (
      <button
        className={`plus${props.insertAt === slot ? " on" : ""}`}
        aria-label={`Add a step ${where}`}
        aria-pressed={props.insertAt === slot}
        title={`Add a step ${where}`}
        onClick={() => props.onInsertAt(props.insertAt === slot ? null : slot)}
      >
        <Icon name="plus" size={14} />
      </button>
    );
  }

  return (
    <div className="flow-frame">
      {linking && (
        <div className="link-hint" role="status">
          <span>Connecting from <b>{from ? stepTitle(catalog, from) : "a step"}</b>: click or drop on the step that should come next.</span>
          <button className="btn sm" onClick={() => setLink(null)}>Cancel</button>
        </div>
      )}
      <div
        className={`track${linking ? " linking" : ""}${dragId ? " dragging" : ""}`}
        ref={track}
        onDragOver={onDragOver}
        onDragLeave={(e) => { if (!track.current?.contains(e.relatedTarget as Node)) setDropSlot(null); }}
        onDrop={onDrop}
        onClick={(e) => { if (e.target === track.current && linking) setLink(null); }}
      >
        <svg className="wires" width={size.w} height={size.h} aria-hidden="true">
          <defs>
            <marker id="arrow" viewBox="0 0 8 8" refX="7" refY="4" markerWidth="8" markerHeight="8" orient="auto">
              <path d="M0,0 L8,4 L0,8 z" fill="#9aa1ad" />
            </marker>
            <marker id="arrow-lit" viewBox="0 0 8 8" refX="7" refY="4" markerWidth="8" markerHeight="8" orient="auto">
              <path d="M0,0 L8,4 L0,8 z" fill="#2f5bea" />
            </marker>
          </defs>
          {edges.map((e) => {
            const a = boxes[e.from], b = boxes[e.to];
            if (!a || !b) return null;
            const { d } = wirePath(a, b, index[e.to] === index[e.from] + 1);
            const on = lit(e.from) && lit(e.to);
            return <path key={`${e.from}-${e.to}`} d={d} className={`wire${on ? " lit" : ""}`} markerEnd={on ? "url(#arrow-lit)" : "url(#arrow)"} />;
          })}
          {link && boxes[link.from] && (
            <path
              className="wire live"
              d={`M${boxes[link.from].x + boxes[link.from].w},${boxes[link.from].y + boxes[link.from].h / 2} L${link.x},${link.y}`}
            />
          )}
        </svg>

        {/* Connections between steps that are not side by side: their remove button sits on the curve. */}
        {edges.filter((e) => boxes[e.from] && boxes[e.to] && index[e.to] !== index[e.from] + 1).map((e) => {
          const { mx, my } = wirePath(boxes[e.from], boxes[e.to], false);
          const a = nodes[index[e.from]], b = nodes[index[e.to]];
          return (
            <button
              key={`x-${e.from}-${e.to}`}
              className="wire-x floating"
              style={{ left: mx - 12, top: my - 12 }}
              aria-label={`Remove the connection from ${stepTitle(catalog, a)} to ${stepTitle(catalog, b)}`}
              title="Remove this connection"
              onClick={() => props.onDisconnect(e.from, e.to)}
            >
              <Icon name="x" size={12} />
            </button>
          );
        })}

        <div className={`gap end${dropSlot === 0 ? " drop" : ""}`}>
          {props.missing.source ? (
            <button className="ghost" onClick={() => props.onAdd("onedrive")}>
              <Icon name="plus" size={18} />
              <span className="strong">Add a source</span>
              <span className="muted tiny">OneDrive, ZIP or folder</span>
            </button>
          ) : plus(0, "at the start")}
        </div>

        {nodes.map((node, i) => {
          const step = catalog.steps[node.type];
          const st = states[node.id];
          const title = stepTitle(catalog, node);
          const marks = props.marks[node.id] ?? [];
          const next = nodes[i + 1];
          const joined = next && hasEdge(edges, node.id, next.id);
          const hasIn = edges.some((e) => e.to === node.id);
          const hasOut = edges.some((e) => e.from === node.id);
          const isSource = SOURCES.includes(node.type);
          const isLast = node.type === "report";
          return (
            <div key={node.id} className="slot-pair">
              <div
                className={`node-wrap${dragId === node.id ? " lifted" : ""}`}
                ref={(el) => { boxesRef.current[node.id] = el; }}
                data-node-id={node.id}
              >
                {!isSource && (
                  <button
                    className={`port in${hasIn ? " joined" : ""}${linking && link?.from !== node.id ? " target" : ""}`}
                    aria-label={linking ? `Connect to ${title}` : `${title}: way in${hasIn ? ", connected" : ", not connected"}`}
                    title={linking ? "Connect here" : hasIn ? "Connected" : "Not connected: drag from another step's right dot to here"}
                    tabIndex={linking ? 0 : -1}
                    onClick={() => finishLink(node.id)}
                  />
                )}
                <button
                  className={`node${props.selected === node.id ? " selected" : ""} tone-${st.tone}${marks.length ? " has-problem" : ""}${linking && link?.from !== node.id ? " target" : ""}`}
                  draggable={!linking}
                  onDragStart={(e) => {
                    e.dataTransfer.setData(NODE_MIME, node.id);
                    e.dataTransfer.effectAllowed = "move";
                    setDragId(node.id);
                  }}
                  onDragEnd={() => { setDragId(null); setDropSlot(null); }}
                  onClick={() => { if (!finishLink(node.id)) props.onSelect(node.id); }}
                  onKeyDown={(e) => {
                    if (e.key === "Delete" || e.key === "Backspace") { e.preventDefault(); props.onRemove(node.id); }
                    else if (e.altKey && e.key === "ArrowLeft" && i > 0) { e.preventDefault(); props.onMove(node.id, i - 1); }
                    else if (e.altKey && e.key === "ArrowRight" && i < nodes.length - 1) { e.preventDefault(); props.onMove(node.id, i + 2); }
                  }}
                  aria-label={`${title}, ${step.kind} step, ${st.label}${marks.length ? `, ${marks.length} problem${marks.length > 1 ? "s" : ""}` : ""}. Show settings`}
                  aria-keyshortcuts="Alt+ArrowLeft Alt+ArrowRight Delete"
                  title={marks.length ? marks.join("\n") : "Drag to move. Alt+arrow keys also move it."}
                >
                  <span className="node-top">
                    <Badge step={step} type={node.type} />
                    {marks.length > 0
                      ? <span className="pill pill-fail"><span className="pill-dot" />{marks.length} problem{marks.length > 1 ? "s" : ""}</span>
                      : <span className={`pill pill-${st.tone}`}><span className="pill-dot" />{st.label}</span>}
                  </span>
                  <span className="node-kind">{step.kind}{node.label?.trim() ? ` · ${step.title}` : ""}</span>
                  <span className="node-title">{title}</span>
                  <span className="muted small ellipsis">{subtitle(step, node.settings)}</span>
                  {st.progress !== undefined && (
                    <span className="bar"><span style={{ width: `${Math.round(st.progress * 100)}%` }} /></span>
                  )}
                </button>
                {!isLast && (
                  <button
                    className={`port out${hasOut ? " joined" : ""}${link?.from === node.id ? " active" : ""}`}
                    aria-label={`Connect ${title} to the next step`}
                    title="Drag to the step that should come next, or click and then click that step"
                    onPointerDown={(e) => {
                      if (e.button !== 0) return;
                      e.preventDefault();
                      skipClick.current = false;
                      press.current = { from: node.id, x: e.clientX, y: e.clientY };
                    }}
                    onClick={(e) => {
                      if (skipClick.current) { skipClick.current = false; return; }
                      if (link?.from === node.id) { setLink(null); return; }
                      const r = e.currentTarget.getBoundingClientRect();
                      setLink({ from: node.id, ...local(r.right + 40, r.top + r.height / 2), dragging: false });
                    }}
                  />
                )}
              </div>

              {next ? (
                <div className={`gap${dropSlot === i + 1 ? " drop" : ""}${joined ? "" : " broken"}`}>
                  {joined ? (
                    <button
                      className="wire-x"
                      aria-label={`Remove the connection from ${title} to ${stepTitle(catalog, next)}`}
                      title="Remove this connection"
                      onClick={() => props.onDisconnect(node.id, next.id)}
                    >
                      <Icon name="x" size={12} />
                    </button>
                  ) : (
                    <button
                      className="wire-join"
                      aria-label={`Connect ${title} to ${stepTitle(catalog, next)}`}
                      title="Connect these two steps"
                      onClick={() => props.onConnect(node.id, next.id)}
                    >
                      <Icon name="link" size={12} /> Connect
                    </button>
                  )}
                  {plus(i + 1, `between ${title} and ${stepTitle(catalog, next)}`)}
                </div>
              ) : (
                <div className={`gap end${dropSlot === nodes.length ? " drop" : ""}`}>
                  {props.missing.report ? (
                    <button className="ghost" onClick={() => props.onAdd("report")}>
                      <Icon name="plus" size={18} />
                      <span className="strong">Add Excel report</span>
                      <span className="muted tiny">Every flow ends with it</span>
                    </button>
                  ) : plus(nodes.length, "at the end")}
                </div>
              )}
            </div>
          );
        })}
      </div>
      <p className="muted tiny flow-help">
        Drag a step to move it. Drag from a step’s right dot to another step to connect them, or click the dot, then the step.
        Hover a connection and press × to remove it. Press Escape to cancel.
      </p>
    </div>
  );
}

// ---------- settings ----------

function LocalPicker(props: { id: string; type: string; value: string; onChange: (v: string) => void }) {
  const [items, setItems] = useState<LocalSource[] | null>(null);
  const [error, setError] = useState("");
  const want = props.type === "folder" ? "folder" : "zip";

  async function load() {
    try {
      setItems(await api<LocalSource[]>("/api/sources/local"));
      setError("");
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "Could not list the archive folder");
    }
  }
  useEffect(() => {
    load();
  }, []);

  const choices = (items ?? []).filter((s) => s.type === want);
  return (
    <>
      <div className="row">
        <Select
          id={props.id}
          className="grow"
          value={props.value}
          onChange={props.onChange}
          placeholder={items === null ? "Loading…" : choices.length ? "Choose…" : want === "zip" ? "No ZIP files found" : "No folders found"}
          options={[
            ...choices.map((s) => ({ value: s.value, label: s.name, hint: s.place, icon: want === "zip" ? "archive" : "folder" })),
            ...(props.value && !choices.some((s) => s.value === props.value) ? [{ value: props.value, label: props.value, hint: "Not found", icon: "alert" }] : []),
          ]}
        />
        <button className="btn icon-only" onClick={load} type="button" aria-label="Refresh the list" title="Refresh the list"><Icon name="refresh" /></button>
      </div>
      {error && <span className="note warn">{error}</span>}
    </>
  );
}

function OneDrivePicker(props: {
  id: string;
  value: string;
  placeholder?: string;
  ready: boolean;
  onChange: (v: string) => void;
}) {
  const [zips, setZips] = useState<OneDriveZip[] | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [who, setWho] = useState<OneDriveStatus | null>(null);

  useEffect(() => {
    api<OneDriveStatus>("/api/onedrive/status").then(setWho).catch(() => undefined);
  }, []);

  async function browse() {
    const path = props.value.replace(/^onedrive:\/?/, "");
    const folder = path.toLowerCase().endsWith(".zip") ? path.split("/").slice(0, -1).join("/") : path;
    setBusy(true);
    try {
      setZips(await api<OneDriveZip[]>(`/api/sources/onedrive?folder=${encodeURIComponent(folder)}`));
      setError("");
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "Could not reach OneDrive");
    } finally {
      setBusy(false);
    }
  }

  return (
    <>
      <div className="row">
        <span className="input-icon grow">
          <Icon name="folder" className="onedrive-input-icon" />
          <input
            id={props.id}
            value={props.value}
            placeholder={props.placeholder}
            onChange={(e) => props.onChange(e.target.value)}
            autoCorrect="off"
            autoCapitalize="none"
            spellCheck={false}
          />
        </span>
        <button className="btn" onClick={browse} disabled={busy} type="button">
          <Icon name="search" />{busy ? "Looking…" : "Browse"}
        </button>
      </div>
      {!props.ready && <span className="note warn">OneDrive is not set up on this computer: see the README, step 4.</span>}
      {props.ready && who?.signed_in && (
        <span className="account compact">
          <span className="avatar" aria-hidden="true">{(who.owner ?? "?").split(/\s+/).map((w) => w[0]).slice(0, 2).join("")}</span>
          <span className="grow"><span className="strong tiny">{who.owner}</span><span className="note tiny">{who.kind} · paths start at root</span></span>
          <span className="pill pill-done"><span className="pill-dot" />Connected</span>
        </span>
      )}
      {props.ready && who && !who.signed_in && <span className="note warn">{who.problem}</span>}
      {error && <span className="note warn">{error}</span>}
      {zips && (
        <div className="picker-list" role="list">
          {zips.length === 0 && <span className="muted small">No ZIP files in that OneDrive folder.</span>}
          {zips.map((z) => (
            <button key={z.location} className="picker-item" role="listitem" onClick={() => { props.onChange(z.location); setZips(null); }} type="button">
              <Icon name="archive" />
              <span className="ellipsis grow">{z.location.replace(/^onedrive:\//, "")}</span>
              <span className="muted tiny">{(z.size / 2 ** 30).toFixed(2)} GB</span>
            </button>
          ))}
        </div>
      )}
    </>
  );
}

export function SettingsPanel(props: {
  catalog: Catalog;
  node: FlowNode | null;
  position: number;
  count: number;
  problems: string[];
  onChange: (key: string, value: string | number | boolean) => void;
  onRename: (label: string) => void;
  onMove: (by: -1 | 1) => void;
  onRemove: () => void;
}) {
  if (!props.node) {
    return (
      <aside className="settings empty" aria-label="Step settings">
        <Icon name="flow" size={28} />
        <p className="muted">Click a step in the flow to see and change its settings.</p>
      </aside>
    );
  }
  const step = props.catalog.steps[props.node.type];
  const env = props.catalog.environment;
  const s = props.node.settings;
  const nameId = `${props.node.id}-label`;
  const heading = props.node.label?.trim() || step.heading || step.title;
  const firstNumberIndex = step.fields.findIndex((f) => f.kind === "number");
  return (
    <aside className="settings" aria-label={`${stepTitle(props.catalog, props.node)} settings`}>
      <div className="settings-head">
        <Badge step={step} type={props.node.type} large />
        <div className="settings-title-col">
          <div className="settings-title-row">
            <h2 className="settings-title">{heading}</h2>
            <span className="step-meta">{step.kind} · step {props.position + 1} of {props.count}</span>
          </div>
          <p className="settings-help">{step.help}</p>
        </div>
        <div className="settings-actions">
          <div className="row tight" role="group" aria-label="Move this step">
            <button type="button" className="btn icon-only" onClick={() => props.onMove(-1)} disabled={props.position === 0} aria-label="Move earlier" title="Move earlier (Alt+←)"><Icon name="left" /></button>
            <button type="button" className="btn icon-only" onClick={() => props.onMove(1)} disabled={props.position >= props.count - 1} aria-label="Move later" title="Move later (Alt+→)"><Icon name="right" /></button>
          </div>
          <button type="button" className="btn danger" onClick={props.onRemove} title="Delete this step. The steps on each side are joined; undo with ⌘Z.">
            <Icon name="trash" />Delete step
          </button>
        </div>
      </div>
      {props.problems.length > 0 && (
        <ul className="step-problems" role="status">
          {props.problems.map((p) => <li key={p}>{p}</li>)}
        </ul>
      )}
      <div className="fields">
        <div className="field field-name">
          <label htmlFor={nameId} className="label field-label">
            <span>Step name</span>
          </label>
          <input
            id={nameId}
            value={props.node.label ?? ""}
            placeholder={step.title}
            maxLength={60}
            onChange={(e) => props.onRename(e.target.value)}
            title={`Shown in the flow. Leave empty to use “${step.title}”.`}
          />
        </div>
        {step.fields.map((f, idx) => {
          const id = `${props.node!.id}-${f.key}`;
          const value = s[f.key] ?? f.default;
          let note = f.note ?? "";
          let warn = false;
          if (f.key === "provider" && value !== "local") {
            if (!env.ai_server) { note = "The company AI server is not set in .env, so these calls will fail."; warn = true; }
            else if (env.ai_server_unencrypted) { note = "Sent over http: document text is not encrypted until the server has https."; warn = true; }
          }
          if (f.key === "provider" && value === "local") note = "Needs Ollama running with qwen3.5:9b on this computer.";
          const fieldClasses = [
            "field",
            `field-${f.kind}`,
            f.kind === "number" && idx === firstNumberIndex ? "field-split" : "",
          ].filter(Boolean).join(" ");
          return (
            <div key={f.key} className={fieldClasses}>
              {f.kind === "toggle" ? (
                <Switch id={id} checked={Boolean(value)} onChange={(v) => props.onChange(f.key, v)} label={f.label} />
              ) : (
                <label htmlFor={id} className="label field-label">
                  <span>{f.label}</span>
                  {f.sublabel && <span className="sublabel">{f.sublabel}</span>}
                </label>
              )}
              {f.kind === "text" && (
                <input
                  id={id}
                  value={String(value)}
                  placeholder={f.placeholder}
                  onChange={(e) => props.onChange(f.key, e.target.value)}
                  autoCorrect={f.key === "file_name" ? "off" : undefined}
                  autoCapitalize={f.key === "file_name" ? "none" : undefined}
                  spellCheck={f.key === "file_name" ? false : undefined}
                />
              )}
              {f.kind === "number" && (
                <NumberField id={id} value={value === "" ? "" : Number(value)} onChange={(v) => props.onChange(f.key, v)} />
              )}
              {f.kind === "select" && (
                <Select id={id} value={String(value)} onChange={(v) => props.onChange(f.key, v)} options={f.options!.map((o) => ({ value: o.value, label: o.label }))} />
              )}
              {f.kind === "local" && <LocalPicker id={id} type={props.node!.type} value={String(value)} onChange={(v) => props.onChange(f.key, v)} />}
              {f.kind === "onedrive" && (
                <OneDrivePicker
                  id={id}
                  value={String(value)}
                  placeholder={f.placeholder}
                  ready={env.onedrive_ready}
                  onChange={(v) => props.onChange(f.key, v)}
                />
              )}
              {note && <span className={`note${warn ? " warn" : ""}`}>{note}</span>}
            </div>
          );
        })}
      </div>
      {step.details && (
        <div className="how-box">
          <div className="how-head">
            <span className="how-icon" aria-hidden="true">
              <Icon name="info" size={14} />
            </span>
            <h3>{step.details.title}</h3>
          </div>
          <ul className="how-list">
            {step.details.items.map((item) => (
              <li key={item}>
                <span className="how-check" aria-hidden="true">
                  <Icon name="check" size={11} />
                </span>
                <span>{item}</span>
              </li>
            ))}
          </ul>
        </div>
      )}
    </aside>
  );
}

// ---------- run panel ----------

const RUN_TEXT: Record<string, string> = {
  queued: "Waiting for the worker",
  running: "Running",
  stopping: "Stopping…",
  stopped: "Stopped",
  completed: "Finished",
  failed: "Failed",
};

function when(iso: string): Date {
  return new Date(/Z|[+-]\d\d:\d\d$/.test(iso) ? iso : iso + "Z");
}

function took(run: Run): string {
  const end = run.finished_at ? when(run.finished_at) : new Date();
  const m = Math.max(0, Math.round((end.getTime() - when(run.created_at).getTime()) / 60000));
  return m < 60 ? `${m} min` : `${Math.floor(m / 60)} h ${m % 60} min`;
}

const STATUS_DOT: Record<string, string> = {
  classified: "#12a150", needs_review: "#e5810b", extracted: "#3b63f5", duplicate: "#8a8f98", skipped: "#b4b9c2", failed: "#dc3b2f",
};

function splitPath(path: string): { name: string; folder: string } {
  const at = path.lastIndexOf("/");
  return at < 0 ? { name: path, folder: "" } : { name: path.slice(at + 1), folder: path.slice(0, at) };
}

export function RunPanel(props: { run: Run | null; history: Run[]; onPickRun: (id: number) => void }) {
  const { run } = props;
  const [docs, setDocs] = useState<Doc[] | null>(null);
  const [filter, setFilter] = useState("");
  const [query, setQuery] = useState("");
  const [open, setOpen] = useState<string | null>(null);
  const [error, setError] = useState("");
  const runId = run?.id;
  const finished = run && !ACTIVE.includes(run.status);

  useEffect(() => {
    setDocs(null);
    if (!runId || !finished) return;
    api<Doc[]>(`/api/runs/${runId}/documents?limit=500${filter ? `&status=${filter}` : ""}`)
      .then((d) => { setDocs(d); setError(""); })
      .catch((e) => setError(e instanceof ApiError ? e.message : "Could not load the files"));
  }, [runId, finished, filter]);

  if (!run) {
    return (
      <section className="run run-empty" aria-label="Run">
        <Icon name="play" size={22} />
        <h2>This flow has not run yet</h2>
        <p className="muted small">Press Run flow at the top right. Progress, the activity log and every file’s result appear here.</p>
      </section>
    );
  }

  const counts = run.counts ?? {};
  const total = Object.values(counts).reduce((a, b) => a + b, 0);
  const tabs = Object.keys(STATUS_TEXT).filter((k) => counts[k]);
  const q = query.trim().toLowerCase();
  const shown = (docs ?? []).filter((d) => !q || [d.id, d.path, d.type, d.summary, d.reason].some((v) => v?.toLowerCase().includes(q)));

  return (
    <section className="run" aria-label="Run">
      <div className="run-head">
        <div className="grow">
          <div className="row tight wrap">
            <h2>Run {run.id}</h2>
            <span className={`pill pill-${run.status}`}><span className="pill-dot" />{RUN_TEXT[run.status]}</span>
          </div>
          <span className="muted small">
            Started {when(run.created_at).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" })}
            {" · "}{run.finished_at ? `took ${took(run)}` : `running for ${took(run)}`}
          </span>
        </div>
        {props.history.length > 1 && (
          <Select
            id="run-pick"
            size="sm"
            align="end"
            label="Run"
            className="run-pick"
            value={String(run.id)}
            onChange={(v) => props.onPickRun(Number(v))}
            options={props.history.map((r) => ({
              value: String(r.id),
              label: `Run ${r.id}`,
              hint: `${RUN_TEXT[r.status]} · ${when(r.created_at).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" })}`,
              icon: "history",
            }))}
          />
        )}
        {run.has_report && (
          <a className="btn primary-soft" href={`/api/runs/${run.id}/report`} title={run.report_name ?? undefined}>
            <Icon name="download" />Download report
          </a>
        )}
      </div>

      {run.status === "queued" && <p className="callout warn">If this does not start, check that the worker is running: <code>python -m backend.workers.run</code></p>}
      {run.error && <p className="callout bad">{run.error}</p>}

      {total > 0 && (
        <div className="stats">
          <div className="stat">
            <span className="stat-label">Files</span>
            <span className="stat-value">{total}</span>
          </div>
          {tabs.map((k) => (
            <button key={k} className={`stat${filter === k ? " on" : ""}`} onClick={() => setFilter(filter === k ? "" : k)} aria-pressed={filter === k}>
              <span className="stat-label"><span className="dot" style={{ background: STATUS_DOT[k] }} />{STATUS_TEXT[k]}</span>
              <span className="stat-value">{counts[k]}<span className="stat-pct">{Math.round((counts[k] / total) * 100)}%</span></span>
            </button>
          ))}
          <div className="stack-bar" aria-hidden="true">
            {tabs.map((k) => <span key={k} style={{ width: `${(counts[k] / total) * 100}%`, background: STATUS_DOT[k] }} />)}
          </div>
        </div>
      )}

      {run.log.length > 0 && (
        <details className="log-box" open={!finished}>
          <summary><Icon name="terminal" />Activity log<span className="muted">{run.log.length} lines</span><Icon name="chevron" size={14} className="log-chevron" /></summary>
          <div className="log" aria-live="polite">
            {run.log.slice(-60).map((line, i) => {
              const m = /^(\d\d:\d\d:\d\d)\s(.*)$/.exec(line);
              return <div key={i}>{m ? <><span className="log-time">{m[1]}</span>{m[2]}</> : line}</div>;
            })}
          </div>
        </details>
      )}

      {finished && (
        <div className="results">
          <div className="toolbar">
            <div className="tabs" role="tablist" aria-label="Show files">
              {["", ...tabs].map((k) => (
                <button key={k || "all"} role="tab" aria-selected={filter === k} className={`tab${filter === k ? " on" : ""}`} onClick={() => setFilter(k)}>
                  {k ? STATUS_TEXT[k] : "All files"}
                  <span className="tab-count">{k ? counts[k] : total || ""}</span>
                </button>
              ))}
            </div>
            <span className="grow" />
            <span className="input-icon search">
              <Icon name="search" />
              <input id="doc-search" type="search" placeholder="Search files, types, summaries" value={query} onChange={(e) => setQuery(e.target.value)} aria-label="Search files" />
            </span>
          </div>
          {error && <p className="callout warn">{error}</p>}
          {docs === null && !error && <div className="table-box skeleton" aria-label="Loading files">{[0, 1, 2, 3].map((i) => <span key={i} />)}</div>}
          {docs && (
            <div className="table-box">
              <table>
                <colgroup>
                  <col style={{ width: "30%" }} />
                  <col style={{ width: "14%" }} />
                  <col style={{ width: "104px" }} />
                  <col style={{ width: "128px" }} />
                  <col />
                </colgroup>
                <thead>
                  <tr><th>File</th><th>Type</th><th>Confidence</th><th>Status</th><th>Summary</th></tr>
                </thead>
                <tbody>
                  {shown.map((d) => {
                    const { name, folder } = splitPath(d.path);
                    const isOpen = open === d.id;
                    return (
                      <tr key={d.id} className={isOpen ? "open" : ""} onClick={() => setOpen(isOpen ? null : d.id)}>
                        <td>
                          <span className="file">
                            <Icon name="text" className="file-icon" />
                            <span className="file-text">
                              <span className="file-name" title={d.path}>{name}</span>
                              <span className="file-meta"><code>{d.id}</code>{folder && <span className="ellipsis" title={folder}>{folder}</span>}</span>
                            </span>
                          </span>
                        </td>
                        <td>{d.type ? <span className="type-chip">{d.type}</span> : <span className="muted">—</span>}</td>
                        <td>{d.confidence ? <span className={`conf conf-${d.confidence.toLowerCase()}`}><i /><i /><i />{d.confidence}</span> : <span className="muted">—</span>}</td>
                        <td><span className="status"><span className="dot" style={{ background: STATUS_DOT[d.status] ?? "#b4b9c2" }} />{STATUS_TEXT[d.status] ?? d.status}</span></td>
                        <td>
                          <p className={`summary${isOpen ? "" : " clamp"}`}>{d.summary ?? <span className="muted">No summary</span>}</p>
                          {d.reason && <p className={`reason${isOpen ? "" : " clamp1"}`}>{d.reason}</p>}
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
              {shown.length === 0 && <div className="table-empty"><Icon name="search" size={20} /><span>No files match{q ? ` “${query}”` : ""}.</span></div>}
            </div>
          )}
          {docs && <span className="note">{docs.length === 500 ? "Showing the first 500 files." : `${shown.length} of ${docs.length} files`} · click a row to read the full summary</span>}
        </div>
      )}
    </section>
  );
}
