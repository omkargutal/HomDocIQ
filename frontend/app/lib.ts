// Types and API calls shared by the dashboard. The API is proxied at /api (see next.config.mjs).

export type Option = { value: string; label: string };
export type Field = {
  key: string;
  kind: "text" | "number" | "toggle" | "select" | "local" | "onedrive";
  label: string;
  sublabel?: string;
  placeholder?: string;
  default: string | number | boolean;
  note?: string;
  options?: Option[];
};
export type Step = {
  stage: "read" | "ai" | "report";
  group: string;
  kind: string;
  title: string;
  heading?: string;
  abbr: string;
  help: string;
  details?: { title: string; items: string[] };
  required?: boolean;
  fields: Field[];
};
export type Settings = Record<string, string | number | boolean>;
export type FlowNode = { id: string; type: string; label?: string; settings: Settings };
export type Edge = { from: string; to: string };
export type FlowDef = { nodes: FlowNode[]; edges?: Edge[] };
export type Problem = { message: string; node: string | null; add: string | null };
export type Environment = { ai_server: boolean; ai_server_unencrypted: boolean; onedrive_ready: boolean };
export type Catalog = { steps: Record<string, Step>; default_flow: FlowDef; environment: Environment };
export type SavedFlow = {
  id: number; name: string; definition: FlowDef; errors: string[]; problems?: Problem[]; updated_at: string;
};
export type RunStatus = "queued" | "running" | "stopping" | "stopped" | "completed" | "failed";
export type Run = {
  id: number;
  flow_id: number;
  status: RunStatus;
  stage: "read" | "ai" | "report" | null;
  read_done: number;
  ai_done: number;
  ai_total: number;
  error: string | null;
  log: string[];
  counts: Record<string, number> | null;
  has_report: boolean;
  report_name: string | null;
  created_at: string;
  finished_at: string | null;
};
export type Doc = {
  id: string;
  path: string;
  type: string | null;
  confidence: string | null;
  summary: string | null;
  status: string;
  reason: string | null;
};
export type OneDriveStatus = { signed_in: boolean; owner?: string; kind?: string; work?: boolean; problem?: string };
export type LocalSource = { name: string; type: "zip" | "folder"; value: string; place: string };
export type OneDriveZip = { location: string; size: number };

export const GROUPS = ["Sources", "Reading", "AI", "Checks", "Output"];
export const SOURCES = ["onedrive", "zip", "folder"];
export const ACTIVE: RunStatus[] = ["queued", "running", "stopping"];
export const STAGES = { read: 0, ai: 1, report: 2 };

export const GROUP_COLORS: Record<string, { tint: string; ink: string }> = {
  Sources: { tint: "#E3ECFF", ink: "#1E3FB0" },
  Reading: { tint: "#E6F4EC", ink: "#16613D" },
  AI: { tint: "#F1E8FF", ink: "#5B2DA8" },
  Checks: { tint: "#FFF1E0", ink: "#8A4B08" },
  Output: { tint: "#E3F2F1", ink: "#0F5C56" },
};

export const STATUS_TEXT: Record<string, string> = {
  classified: "Classified",
  needs_review: "Needs review",
  extracted: "Read, no AI",
  duplicate: "Duplicate",
  skipped: "Skipped",
  failed: "Failed",
};

let counter = 0;
export function newNodeId(): string {
  counter += 1;
  return `n${Date.now().toString(36)}${counter}`;
}

export function defaults(step: Step): Settings {
  return Object.fromEntries(step.fields.map((f) => [f.key, f.default]));
}

export class ApiError extends Error {}

export async function api<T>(path: string, init?: RequestInit): Promise<T> {
  let res: Response;
  try {
    res = await fetch(path, {
      ...init,
      headers: init?.body ? { "Content-Type": "application/json" } : undefined,
      cache: "no-store",
    });
  } catch {
    throw new ApiError("Cannot reach the API. Is it running?");
  }
  if (!res.ok) {
    let detail = `The API answered ${res.status}`;
    try {
      const body = await res.json();
      if (typeof body.detail === "string") detail = body.detail;
    } catch {
      /* not JSON */
    }
    throw new ApiError(detail);
  }
  return res.status === 204 ? (undefined as T) : res.json();
}

// ---------- connections ----------
// Steps run one after another. The list order is where a step is drawn; the edges say what runs next.
// Every change below keeps the chain joined: a step added on a connection goes between its two ends,
// and a step taken out has its two neighbours joined to each other.

export type Graph = { nodes: FlowNode[]; edges: Edge[] };

export function chain(nodes: FlowNode[]): Edge[] {
  return nodes.slice(1).map((n, i) => ({ from: nodes[i].id, to: n.id }));
}

export function hasEdge(edges: Edge[], from: string, to: string): boolean {
  return edges.some((e) => e.from === from && e.to === to);
}

/** Put node at position slot (0 = first) and join it to its neighbours. */
export function insertNode(g: Graph, slot: number, node: FlowNode): Graph {
  const prev = g.nodes[slot - 1];
  const next = g.nodes[slot];
  const nodes = [...g.nodes];
  nodes.splice(slot, 0, node);
  let edges = g.edges;
  if (prev && next && hasEdge(edges, prev.id, next.id)) {
    edges = edges.filter((e) => !(e.from === prev.id && e.to === next.id));
    edges = [...edges, { from: prev.id, to: node.id }, { from: node.id, to: next.id }];
  } else {
    if (prev && !edges.some((e) => e.from === prev.id)) edges = [...edges, { from: prev.id, to: node.id }];
    if (next && !edges.some((e) => e.to === next.id)) edges = [...edges, { from: node.id, to: next.id }];
  }
  return { nodes, edges };
}

/** Take a node out and join the step before it to the step after it. */
export function removeNode(g: Graph, id: string): Graph {
  const into = g.edges.filter((e) => e.to === id);
  const out = g.edges.filter((e) => e.from === id);
  let edges = g.edges.filter((e) => e.from !== id && e.to !== id);
  if (into.length === 1 && out.length === 1 && into[0].from !== out[0].to
      && !edges.some((e) => e.from === into[0].from || e.to === out[0].to)) {
    edges = [...edges, { from: into[0].from, to: out[0].to }];
  }
  return { nodes: g.nodes.filter((n) => n.id !== id), edges };
}

/** Move a node to position slot, counted in the list before the move (0..length). */
export function moveNode(g: Graph, id: string, slot: number): Graph {
  const at = g.nodes.findIndex((n) => n.id === id);
  if (at < 0 || slot === at || slot === at + 1) return g;
  const node = g.nodes[at];
  return insertNode(removeNode(g, id), slot > at ? slot - 1 : slot, node);
}

/** Swap one node for another in the same place, keeping its connections. */
export function replaceNode(g: Graph, id: string, node: FlowNode): Graph {
  const swap = (x: string) => (x === id ? node.id : x);
  return {
    nodes: g.nodes.map((n) => (n.id === id ? node : n)),
    edges: g.edges.map((e) => ({ from: swap(e.from), to: swap(e.to) })),
  };
}

/** Join from -> to. A step has one way in and one way out, so older connections at either end go. */
export function connect(edges: Edge[], from: string, to: string): Edge[] {
  if (from === to) return edges;
  return [...edges.filter((e) => e.from !== from && e.to !== to), { from, to }];
}

export function disconnect(edges: Edge[], from: string, to: string): Edge[] {
  return edges.filter((e) => !(e.from === from && e.to === to));
}

/** Edges that still name steps in the flow, without repeats. */
export function cleanEdges(nodes: FlowNode[], edges: Edge[] | undefined): Edge[] {
  if (!edges) return chain(nodes);
  const ids = new Set(nodes.map((n) => n.id));
  const out: Edge[] = [];
  for (const e of edges) {
    if (ids.has(e.from) && ids.has(e.to) && e.from !== e.to && !hasEdge(out, e.from, e.to)) out.push({ from: e.from, to: e.to });
  }
  return out;
}

export function stepTitle(catalog: Catalog, node: FlowNode): string {
  return node.label?.trim() || catalog.steps[node.type].title;
}
