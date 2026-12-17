"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { FlowCanvas, Palette, RunPanel, SettingsPanel } from "./components";
import { Icon, Menu, Select, Switch } from "./ui";
import {
  ACTIVE, api, ApiError, Catalog, chain, cleanEdges, connect, defaults, disconnect, Edge, FlowNode, Graph, insertNode,
  moveNode, newNodeId, Problem, removeNode, replaceNode, Run, SavedFlow, SOURCES, STAGES, stepTitle,
} from "./lib";

/** Where a new step goes when no + was chosen: in its stage, keeping Document type first and Checks last. */
function defaultSpot(catalog: Catalog, nodes: FlowNode[], type: string): number {
  const stage = STAGES[catalog.steps[type].stage];
  const stageOf = (n: FlowNode) => STAGES[catalog.steps[n.type].stage];
  if (SOURCES.includes(type)) return 0;
  if (type === "classify") {
    const i = nodes.findIndex((n) => stageOf(n) >= stage);
    return i < 0 ? nodes.length : i;
  }
  if (catalog.steps[type].stage === "ai" && type !== "checks") {
    const checks = nodes.findIndex((n) => n.type === "checks");
    if (checks >= 0) return checks;
  }
  const i = nodes.findIndex((n) => stageOf(n) > stage);
  return i < 0 ? nodes.length : i;
}

const FILE_KIND = "homdociq-flow";
type Opened = { id: number | null; name: string; nodes: FlowNode[]; edges?: Edge[] };

export default function Home() {
  const [catalog, setCatalog] = useState<Catalog | null>(null);
  const [flows, setFlows] = useState<SavedFlow[]>([]);
  const [flowId, setFlowId] = useState<number | null>(null);
  const [name, setName] = useState("New flow");
  const [nodes, setNodes] = useState<FlowNode[]>([]);
  const [edges, setEdges] = useState<Edge[]>([]);
  const [past, setPast] = useState<Graph[]>([]);
  const [saved, setSaved] = useState("");
  const [problems, setProblems] = useState<Problem[]>([]);
  const [message, setMessage] = useState("");
  const [selected, setSelected] = useState<string | null>(null);
  const [insertAt, setInsertAt] = useState<number | null>(null);
  const [runs, setRuns] = useState<Run[]>([]);
  const [viewRunId, setViewRunId] = useState<number | null>(null);
  const [fresh, setFresh] = useState(false);
  const [busy, setBusy] = useState(false);
  const importer = useRef<HTMLInputElement>(null);

  const snapshot = JSON.stringify({ name, nodes, edges });
  const dirty = flowId === null || snapshot !== saved;
  const untouched = flowId === null ? snapshot === saved : !dirty;
  const latest = runs[0] ?? null;
  const active = latest !== null && ACTIVE.includes(latest.status);
  const shownRun = runs.find((r) => r.id === viewRunId) ?? latest;

  const show = useCallback((e: unknown) => setMessage(e instanceof ApiError ? e.message : "Something went wrong"), []);

  /** Show a flow: a saved one, one loaded from a file (id null) or, with null, a new copy of the default flow. */
  const open = useCallback((f: Opened | null, cat: Catalog) => {
    let ns: FlowNode[], es: Edge[];
    if (f) {
      ns = f.nodes;
      es = cleanEdges(ns, f.edges);
    } else {
      ns = cat.default_flow.nodes.map((n) => ({ ...n, id: newNodeId(), settings: { ...n.settings } }));
      es = chain(ns);
    }
    const nm = f ? f.name : "New flow";
    setFlowId(f?.id ?? null);
    setName(nm);
    setNodes(ns);
    setEdges(es);
    setPast([]);
    setSaved(JSON.stringify({ name: nm, nodes: ns, edges: es }));
    setProblems([]);
    setSelected(ns[0]?.id ?? null);
    setInsertAt(null);
    setRuns([]);
    setViewRunId(null);
    setFresh(false);
    setMessage("");
  }, []);

  const openSaved = useCallback((f: SavedFlow | null, cat: Catalog) => {
    open(f ? { id: f.id, name: f.name, nodes: f.definition.nodes, edges: f.definition.edges } : null, cat);
  }, [open]);

  useEffect(() => {
    (async () => {
      try {
        const [cat, list] = await Promise.all([api<Catalog>("/api/catalog"), api<SavedFlow[]>("/api/flows")]);
        setCatalog(cat);
        setFlows(list);
        openSaved(list[0] ?? null, cat);
      } catch (e) {
        show(e);
      }
    })();
  }, [openSaved, show]);

  // Check the flow while it is edited.
  useEffect(() => {
    if (!catalog) return;
    const timer = setTimeout(() => {
      api<{ errors: string[]; problems?: Problem[] }>("/api/flows/check", { method: "POST", body: JSON.stringify({ nodes, edges }) })
        // an API started before step problems existed sends only the messages
        .then((r) => setProblems(r.problems ?? r.errors.map((message) => ({ message, node: null, add: null }))))
        .catch(() => undefined);
    }, 250);
    return () => clearTimeout(timer);
  }, [nodes, edges, catalog]);

  // Follow this flow's runs: every 2 seconds while one is active.
  const loadRuns = useCallback(async () => {
    if (flowId === null) return;
    try {
      setRuns(await api<Run[]>(`/api/runs?flow_id=${flowId}&limit=10`));
    } catch (e) {
      show(e);
    }
  }, [flowId, show]);
  const activeRef = useRef(active);
  activeRef.current = active;
  useEffect(() => {
    loadRuns();
    let timer: ReturnType<typeof setTimeout>;
    const tick = () => {
      timer = setTimeout(async () => {
        await loadRuns();
        tick();
      }, activeRef.current ? 2000 : 10000);
    };
    tick();
    return () => clearTimeout(timer);
  }, [loadRuns]);

  // ---------- changing the flow ----------

  /** Every change to the steps or connections goes through here, so it can be undone. */
  function apply(g: Graph, select?: string | null) {
    setPast((p) => [...p.slice(-49), { nodes, edges }]);
    setNodes(g.nodes);
    setEdges(g.edges);
    if (select !== undefined) setSelected(select);
    setInsertAt(null);
  }

  function undo() {
    const last = past[past.length - 1];
    if (!last) return;
    setPast(past.slice(0, -1));
    setNodes(last.nodes);
    setEdges(last.edges);
    if (!last.nodes.some((n) => n.id === selected)) setSelected(last.nodes[0]?.id ?? null);
    setMessage("Undone.");
  }

  /** Add a step of this type at slot, or switch the source. A step already in the flow is moved there instead. */
  function place(type: string, slot: number | null) {
    if (!catalog) return;
    const g = { nodes, edges };
    const existing = nodes.find((n) => n.type === type);
    if (existing) {
      if (slot === null) setSelected(existing.id);
      else apply(moveNode(g, existing.id, slot), existing.id);
      return;
    }
    const node: FlowNode = { id: newNodeId(), type, settings: defaults(catalog.steps[type]) };
    const source = nodes.find((n) => SOURCES.includes(n.type));
    if (SOURCES.includes(type) && source) {
      const swapped = replaceNode(g, source.id, node);
      apply(slot === null ? swapped : moveNode(swapped, node.id, slot), node.id);
      setMessage(`Source switched to ${catalog.steps[type].title}.`);
      return;
    }
    apply(insertNode(g, slot ?? defaultSpot(catalog, nodes, type), node), node.id);
  }

  function removeStep(id: string) {
    if (!catalog) return;
    const i = nodes.findIndex((n) => n.id === id);
    if (i < 0) return;
    const g = removeNode({ nodes, edges }, id);
    apply(g, g.nodes[Math.max(0, i - 1)]?.id ?? null);
    setMessage(`Deleted ${stepTitle(catalog, nodes[i])}. Press ⌘Z to undo.`);
  }

  function moveStep(id: string, slot: number) {
    apply(moveNode({ nodes, edges }, id, slot));
  }

  function changeSetting(key: string, value: string | number | boolean) {
    setNodes((list) => list.map((n) => (n.id === selected ? { ...n, settings: { ...n.settings, [key]: value } } : n)));
  }

  function rename(label: string) {
    setNodes((list) => list.map((n) => {
      if (n.id !== selected) return n;
      const { label: _old, ...rest } = n;
      return label ? { ...rest, label } : rest;
    }));
  }

  // ---------- saving and loading ----------

  async function save(): Promise<SavedFlow | null> {
    if (!name.trim()) {
      setMessage("Give the flow a name first.");
      return null;
    }
    setBusy(true);
    try {
      const body = JSON.stringify({ name: name.trim(), definition: { nodes, edges } });
      const f = flowId === null
        ? await api<SavedFlow>("/api/flows", { method: "POST", body })
        : await api<SavedFlow>(`/api/flows/${flowId}`, { method: "PUT", body });
      setFlowId(f.id);
      setSaved(JSON.stringify({ name: f.name, nodes: f.definition.nodes, edges: cleanEdges(f.definition.nodes, f.definition.edges) }));
      setName(f.name);
      setFlows(await api<SavedFlow[]>("/api/flows"));
      setMessage(f.errors.length ? "Saved, but it can’t run until the problems are fixed." : "Saved.");
      return f;
    } catch (e) {
      show(e);
      return null;
    } finally {
      setBusy(false);
    }
  }

  async function run() {
    const f = dirty ? await save() : flows.find((x) => x.id === flowId) ?? null;
    if (!f) return;
    if (f.errors.length) {
      setMessage("Fix the problems listed above the flow, then run it.");
      return;
    }
    setBusy(true);
    try {
      await api<Run>(`/api/flows/${f.id}/runs`, { method: "POST", body: JSON.stringify({ fresh }) });
      setViewRunId(null);
      setFresh(false);
      setMessage("Run started.");
      setRuns(await api<Run[]>(`/api/runs?flow_id=${f.id}&limit=10`));
    } catch (e) {
      show(e);
    } finally {
      setBusy(false);
    }
  }

  async function stop() {
    if (!latest) return;
    try {
      await api<Run>(`/api/runs/${latest.id}/stop`, { method: "POST" });
      await loadRuns();
    } catch (e) {
      show(e);
    }
  }

  async function remove() {
    if (flowId === null || !catalog) return;
    if (!window.confirm(`Delete the flow "${name}" and its run history? Reports already written stay in data/reports.`)) return;
    try {
      await api(`/api/flows/${flowId}`, { method: "DELETE" });
      const list = await api<SavedFlow[]>("/api/flows");
      setFlows(list);
      openSaved(list[0] ?? null, catalog);
    } catch (e) {
      show(e);
    }
  }

  function leaveOk(): boolean {
    return untouched || window.confirm("You have changes that are not saved. Leave without saving?");
  }

  function switchTo(value: string) {
    if (!catalog || !leaveOk()) return;
    openSaved(value === "new" ? null : flows.find((f) => String(f.id) === value) ?? null, catalog);
  }

  /** Download the flow as a file, to keep or to load on another computer. */
  function exportFlow() {
    const blob = new Blob([JSON.stringify({ kind: FILE_KIND, version: 1, name, definition: { nodes, edges } }, null, 2)],
      { type: "application/json" });
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = `${name.trim().replace(/[^\w .()-]+/g, "_") || "flow"}.homdociq.json`;
    a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 1000);
    setMessage("Flow downloaded as a file.");
  }

  async function importFlow(file: File) {
    if (!catalog || !leaveOk()) return;
    try {
      if (file.size > 1_000_000) throw new Error("too big");
      const data = JSON.parse(await file.text());
      const def = data?.definition;
      const ok = data?.kind === FILE_KIND && Array.isArray(def?.nodes) && def.nodes.length <= 30
        && def.nodes.every((n: FlowNode) => n && typeof n.id === "string" && n.type in catalog.steps
          && n.settings && typeof n.settings === "object");
      if (!ok) throw new Error("not a flow");
      const ns: FlowNode[] = def.nodes.map((n: FlowNode) => ({
        id: n.id, type: n.type, settings: { ...defaults(catalog.steps[n.type]), ...n.settings },
        ...(typeof n.label === "string" && n.label.trim() ? { label: n.label.slice(0, 60) } : {}),
      }));
      const nm = `${String(data.name ?? "Flow").slice(0, 180)} (loaded)`;
      open({ id: null, name: nm, nodes: ns, edges: Array.isArray(def.edges) ? def.edges : undefined }, catalog);
      setSaved("");                     // a loaded flow is not saved here yet
      setMessage("Flow loaded from the file. Save it to keep it here.");
    } catch {
      setMessage("That file is not a HomDocIQ flow.");
    }
  }

  // ⌘S saves; ⌘Z undoes, outside text boxes.
  const keys = useRef({ save, undo });
  keys.current = { save, undo };
  useEffect(() => {
    function onKey(e: KeyboardEvent) {
      if (!(e.metaKey || e.ctrlKey)) return;
      const typing = (e.target as HTMLElement)?.closest?.("input, select, textarea");
      if (e.key.toLowerCase() === "s") { e.preventDefault(); keys.current.save(); }
      else if (e.key.toLowerCase() === "z" && !e.shiftKey && !typing) { e.preventDefault(); keys.current.undo(); }
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  const selectedNode = useMemo(() => nodes.find((n) => n.id === selected) ?? null, [nodes, selected]);
  const marks = useMemo(() => {
    const m: Record<string, string[]> = {};
    for (const p of problems) if (p.node) (m[p.node] ??= []).push(p.message);
    return m;
  }, [problems]);

  if (!catalog) {
    return (
      <main className="loading">
        <span className="logo" aria-hidden="true">IQ</span>
        <h1>HomDocIQ</h1>
        <p>{message || "Loading…"}</p>
        {message && <p className="muted">Start the API with: uvicorn backend.api.main:app --host 127.0.0.1</p>}
      </main>
    );
  }

  const position = selectedNode ? nodes.indexOf(selectedNode) : -1;
  const missing = {
    source: !nodes.some((n) => SOURCES.includes(n.type)),
    report: !nodes.some((n) => n.type === "report"),
  };

  return (
    <div className="app">
      <header className="topbar">
        <div className="brand">
          <span className="logo" aria-hidden="true">
            <svg width="18" height="18" viewBox="0 0 24 24" fill="none"><path d="M4 11.5 12 5l8 6.5V19a1 1 0 0 1-1 1h-4.5v-5.5h-5V20H5a1 1 0 0 1-1-1z" fill="currentColor" /></svg>
          </span>
          <span className="brand-name">HomDocIQ</span>
        </div>
        <span className="crumb-sep" aria-hidden="true">/</span>
        <Select
          id="flow-select"
          label="Flow"
          className="flow-pick"
          value={flowId === null ? "new" : String(flowId)}
          onChange={switchTo}
          options={[
            ...(flowId === null ? [{ value: "new", label: name, hint: "Not saved yet", icon: "flow", group: "Flows" }] : []),
            ...flows.map((f) => ({
              value: String(f.id),
              label: f.name,
              icon: "flow",
              group: "Flows",
              hint: f.errors.length ? `${f.errors.length} problem${f.errors.length > 1 ? "s" : ""}` : `${f.definition.nodes.length} steps`,
            })),
            ...(flowId !== null ? [{ value: "new", label: "New flow", icon: "plus", group: "Create" }] : []),
          ]}
        />
        <span className="grow" />
        {active ? (
          <button className="btn stop" onClick={stop} disabled={latest?.status === "stopping"}>
            <Icon name="stop" size={14} />
            {latest?.status === "stopping" ? "Stopping…" : "Stop run"}
          </button>
        ) : (
          <button className="btn primary" onClick={run} disabled={busy}>
            <Icon name="play" size={14} />
            Run flow
          </button>
        )}
      </header>

      <div className="workspace">
        <Palette catalog={catalog} nodes={nodes} insertAt={insertAt} onPick={(t) => place(t, insertAt)} />
        <main className="canvas">
          <div className="flow-bar">
            <label className="flow-name" title="Rename this flow">
              <span className="sr-only">Flow name</span>
              <input id="flow-name" value={name} onChange={(e) => setName(e.target.value)} maxLength={200} spellCheck={false} />
            </label>
            <span className="grow" />
            <span className={`save-state${dirty ? " dirty" : ""}`} aria-live="polite" title={message || undefined}>
              <span className="dot" />
              <span className="status-text">{message || (dirty ? "Unsaved changes" : "All changes saved")}</span>
            </span>
            <div className="row tight" role="group" aria-label="Flow file">
              <button className="btn icon-only" onClick={undo} disabled={!past.length} title="Undo (⌘Z)" aria-label="Undo">
                <Icon name="undo" />
              </button>
              <Menu
                label="More flow actions"
                items={[
                  { label: "Export as file", icon: "download", onSelect: exportFlow },
                  { label: "Import from file…", icon: "upload", onSelect: () => importer.current?.click() },
                  "divider",
                  { label: "Delete flow", icon: "trash", danger: true, disabled: flowId === null || active, onSelect: remove },
                ]}
              />
              <button className="btn" onClick={save} disabled={busy || !dirty} title="Save (⌘S)">
                Save <kbd>⌘S</kbd>
              </button>
            </div>
            <input
              ref={importer}
              type="file"
              accept=".json,application/json"
              hidden
              onChange={(e) => { const f = e.target.files?.[0]; e.target.value = ""; if (f) importFlow(f); }}
            />
            <div title="Read files again that an earlier run of this source already did">
              <Switch id="fresh" checked={fresh} onChange={setFresh} disabled={active} label="Re-read all files" />
            </div>
          </div>
          <div className={`check-bar${problems.length ? " bad" : " good"}`} role="status">
            {problems.length === 0 ? (
              <span className="row tight"><Icon name="ok" /><span><b>Ready to run.</b> Every step is connected and set up.</span></span>
            ) : (
              <>
                <span className="row tight"><Icon name="alert" /><b>{problems.length} problem{problems.length > 1 ? "s" : ""} to fix before this flow can run</b></span>
                <ul>
                  {problems.map((p) => (
                    <li key={p.message}>
                      <span>{p.message}</span>
                      {p.add && catalog.steps[p.add] && (
                        <button className="link-btn" onClick={() => place(p.add!, null)}>
                          Add {SOURCES.includes(p.add) ? "a source" : catalog.steps[p.add].title}
                        </button>
                      )}
                      {p.node && nodes.some((n) => n.id === p.node) && (
                        <button className="link-btn" onClick={() => setSelected(p.node)}>Show step</button>
                      )}
                    </li>
                  ))}
                </ul>
              </>
            )}
          </div>
          <div className="canvas-scroll">
            <FlowCanvas
              catalog={catalog}
              nodes={nodes}
              edges={edges}
              selected={selected}
              insertAt={insertAt}
              run={shownRun}
              marks={marks}
              missing={missing}
              onSelect={setSelected}
              onInsertAt={setInsertAt}
              onMove={moveStep}
              onDropStep={(type, slot) => place(type, slot)}
              onConnect={(a, b) => apply({ nodes, edges: connect(edges, a, b) })}
              onDisconnect={(a, b) => apply({ nodes, edges: disconnect(edges, a, b) })}
              onRemove={removeStep}
              onAdd={(t) => place(t, null)}
            />
          </div>
          <div className="details">
            <SettingsPanel
              catalog={catalog}
              node={selectedNode}
              position={position}
              count={nodes.length}
              problems={selectedNode ? marks[selectedNode.id] ?? [] : []}
              onChange={changeSetting}
              onRename={rename}
              onMove={(by) => selectedNode && moveStep(selectedNode.id, by < 0 ? position - 1 : position + 2)}
              onRemove={() => selectedNode && removeStep(selectedNode.id)}
            />
            <RunPanel run={shownRun} history={runs} onPickRun={setViewRunId} />
          </div>
        </main>
      </div>
    </div>
  );
}
