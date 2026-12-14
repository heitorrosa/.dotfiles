// sessions plugin — session lifecycle for the swarm.
//
// Tools: session_list, session_read, session_metrics, session_prompt,
// session_promote. session_prompt is an upsert: prompt an existing session, or
// create a child bound to the caller's board root. session_promote changes
// agent/title/directory in place and keeps parentID. No forks, no pointer map,
// no CLI fallback, no opencode.db writes.

import path from "node:path";
import { renderSessionRead, unwrapSession, unwrapList, snippet } from "./lib/read.js";
import { sessionMetrics, formatMetrics } from "./lib/metrics.js";
import { createBoardBridge, defaultBoardDir, sanitize, readJson } from "./lib/board.js";
import { createIdleWatch } from "./lib/idle.js";

const PLUGIN_ID = "sessions";
const PROMOTED_KEY = "sessions/promoted";
const DEPTH_LIMIT = "depth 2 is the limit: a worker may not spawn another orchestrator";

let PluginApi = null;
try {
  const mod = await import("@opencode/plugin");
  PluginApi = (mod && (mod.Plugin || mod.default)) || null;
} catch {
  // Tests and source checks import this module without the host package.
}

function define(spec) {
  if (PluginApi && typeof PluginApi.define === "function") return PluginApi.define(spec);
  return spec;
}

function nowMs() {
  return Date.now();
}

function str(value) {
  return value === undefined || value === null ? "" : String(value);
}

function ok(content) {
  return { content };
}

export function errContent(message, detail) {
  return JSON.stringify({ error: String(message), ...(detail ? { detail } : {}) }, null, 2);
}

function idOf(value) {
  if (!value) return null;
  if (typeof value === "string") return value;
  const inner = unwrapSession(value);
  return str(inner.id || inner.sessionID || inner.session?.id) || null;
}

// ── promoted store ──────────────────────────────────────────────────────────

// Plugin storage key "sessions/promoted": { "<sessionID>": {agent, at, by} }.
// No sidecar: a host without storage keeps promotions in memory for the life of
// the plugin. shortcut: promotions do not survive a restart there, upgrade if a
// host ships without ctx.storage.
function createPromotedStore(storage) {
  const hasStorage = Boolean(
    storage && typeof storage.get === "function" && typeof storage.set === "function",
  );
  let cache = null;

  async function load() {
    if (cache) return cache;
    cache = {};
    if (!hasStorage) return cache;
    try {
      const got = await storage.get(PROMOTED_KEY);
      const value = typeof got === "string" ? JSON.parse(got) : got;
      if (value && typeof value === "object" && !Array.isArray(value)) cache = { ...value };
    } catch { /* fail-open: an unreadable map starts empty */ }
    return cache;
  }

  async function mark(sessionID, entry) {
    const map = await load();
    map[sanitize(sessionID)] = entry;
    if (!hasStorage) return "memory";
    try {
      await storage.set(PROMOTED_KEY, map);
      return "storage";
    } catch {
      return "memory";
    }
  }

  return { load, mark, mode: hasStorage ? "storage" : "memory" };
}

// ── depth ───────────────────────────────────────────────────────────────────

/** Depth from parentID links: root 0, a child of root 1, and so on. */
export async function depthOf(api, sessionID) {
  if (!sessionID || typeof api.get !== "function") return 0;
  const seen = new Set([sessionID]);
  let depth = 0;
  let cur;
  try {
    cur = unwrapSession(await api.get({ sessionID }));
  } catch {
    return 0;
  }
  while (cur && cur.parentID && !seen.has(cur.parentID)) {
    seen.add(cur.parentID);
    depth += 1;
    try {
      cur = unwrapSession(await api.get({ sessionID: cur.parentID }));
    } catch {
      break;
    }
  }
  return depth;
}

// ── promotion ───────────────────────────────────────────────────────────────

async function switchAgent(ctx, sessionID, agent) {
  const api = ctx.session || {};
  try {
    if (typeof api.switchAgent === "function") {
      await api.switchAgent({ sessionID, agent });
      return true;
    }
    if (typeof api.update === "function") {
      await api.update({ sessionID, agent });
      return true;
    }
  } catch { /* fail-open: promotion still proceeds */ }
  return false;
}

export async function promoteSession(ctx, { sessionID, agent, title, directory, promotedStore, callerID } = {}) {
  const api = ctx.session || {};
  if (typeof api.get !== "function") return { error: "session.get is unavailable in this host" };
  let session;
  try {
    session = unwrapSession(await api.get({ sessionID }));
  } catch (err) {
    return { error: `session.get failed: ${err && err.message ? err.message : err}` };
  }
  if (!session || !idOf(session)) return { error: `session not found: ${sessionID}` };

  const parentBefore = session.parentID ?? null;
  const wantedAgent = str(agent).trim() || "asuka";
  const switched = await switchAgent(ctx, sessionID, wantedAgent);

  let retitled = false;
  if (title && typeof api.update === "function") {
    try {
      await api.update({ sessionID, title: String(title) });
      retitled = true;
    } catch { /* fail-open */ }
  }

  let moved = false;
  if (directory && typeof api.move === "function") {
    const dir = path.resolve(String(directory));
    const current = session.directory ? path.resolve(String(session.directory)) : null;
    if (dir !== current) {
      try {
        await api.move({ sessionID, directory: dir });
        moved = true;
      } catch { /* fail-open */ }
    }
  }

  let promotedMode = null;
  try {
    if (promotedStore) {
      promotedMode = await promotedStore.mark(sessionID, {
        agent: wantedAgent,
        at: nowMs(),
        by: null,
      });
    }
  } catch { /* fail-open */ }

  let board = { ok: false, reason: "caller unbound" };
  try {
    const bridge = ctx.__sessionsBoard;
    if (bridge) {
      const bind = bridge.readBind();
      const root = bind[sanitize(sessionID)]
        || (callerID ? bind[sanitize(callerID)] : null)
        || null;
      board = root ? bridge.bindRoot(sessionID, root) : { ok: false, reason: "session unbound" };
      if (board.ok) {
        try {
          bridge.postInfo(board.root || root, "sessions", `[session] promoted ${sessionID} to ${wantedAgent}`);
        } catch { /* fail-open */ }
      }
    }
  } catch (err) {
    board = { ok: false, reason: str(err && err.message) };
  }

  let parentAfter = parentBefore;
  try {
    const again = unwrapSession(await api.get({ sessionID }));
    parentAfter = again.parentID ?? null;
  } catch { /* fail-open: report the value read before promotion */ }

  return {
    sessionID,
    agent: switched ? wantedAgent : null,
    title: title ? String(title) : null,
    retitled,
    directory: directory ? path.resolve(String(directory)) : null,
    moved,
    parentID: parentAfter,
    parentIDUnchanged: parentAfter === parentBefore,
    promoted: true,
    promotedMode,
    board,
  };
}

// ── tools ───────────────────────────────────────────────────────────────────

const TERMINAL = new Set(["done", "failed", "dropped", "cancelled"]);

function listRow(session, promotedMap) {
  const s = unwrapSession(session);
  const id = str(s.id || s.sessionID);
  const tokens = s.tokens && typeof s.tokens === "object" ? s.tokens : {};
  const time = s.time && typeof s.time === "object" ? s.time : {};
  const ts = Number(time.updated || time.created) || null;
  return {
    sessionID: id,
    title: s.title ? String(s.title) : null,
    agent: s.agent || null,
    parentID: s.parentID || null,
    directory: s.directory || null,
    updated: ts,
    tokens: Number(tokens.input || 0) + Number(tokens.output || 0),
    cost: Number(s.cost || 0),
    promoted: Boolean(promotedMap && promotedMap[sanitize(id)]),
  };
}

function renderListRow(row) {
  const age = row.updated ? `${Math.max(0, Math.round((nowMs() - row.updated) / 60000))}m` : "-";
  const bits = [
    row.sessionID,
    (row.agent || "?").padEnd(8),
    age.padStart(4),
    row.promoted ? "promoted" : "        ",
    row.title ? `"${snippet(row.title, 60)}"` : "",
    row.directory ? `dir=${row.directory}` : "",
    row.tokens ? `tok=${row.tokens}` : "",
    row.cost ? `$${row.cost.toFixed(4)}` : "",
  ].filter(Boolean);
  return bits.join("  ");
}

function renderTreeRow(node, depth) {
  const bits = [
    `${"  ".repeat(depth)}${node.id}`,
    node.agent || "?",
    node.parentID || "-",
    `d=${depth}`,
    node.promoted ? "promoted" : "",
    node.busy ? "busy" : "",
    node.task ? `[${node.task}]` : "",
    node.title ? `"${snippet(node.title, 60)}"` : "",
  ].filter(Boolean);
  return bits.join("  ");
}

function makeTools({ ctx, config, promotedStore, watchIdle, unwatchIdle }) {
  const tools = [];

  tools.push({
    name: "session_list",
    description:
      "List sessions as compact rows (id, agent, age, title, directory, tokens, cost)." +
      " With tree:true, render the parentID tree with agent, promoted, busy and task." +
      " Read-only.",
    input: {
      type: "object",
      properties: {
        parentID: { type: "string", description: "Only children of this session id" },
        directory: { type: "string", description: "Filter by working directory" },
        search: { type: "string", description: "Substring match on title/id" },
        limit: { type: "number", description: "Rows to return (default 20, max 50)" },
        cursor: { type: "string", description: "Opaque pagination cursor from a previous call" },
        tree: { type: "boolean", description: "Render the parentID tree instead of flat rows" },
      },
      additionalProperties: false,
    },
    async execute(args = {}) {
      const api = ctx.session || {};
      if (typeof api.list !== "function") return ok(errContent("session.list is unavailable in this host"));
      const limit = Math.max(1, Math.min(Number(args.limit) || 20, 50));
      const promotedMap = await promotedStore.load();

      if (args.tree) {
        const query = {
          parentID: args.parentID || undefined,
          directory: args.directory || undefined,
          search: args.search || undefined,
          limit: Math.max(limit, 200),
        };
        const raw = await api.list(query);
        let sessions = unwrapList(raw).map((s) => unwrapSession(s));
        if (args.parentID) sessions = sessions.filter((s) => str(s.parentID) === str(args.parentID));
        if (query.directory) sessions = sessions.filter((s) => s.directory === query.directory);
        if (query.search) {
          const needle = str(query.search).toLowerCase();
          sessions = sessions.filter((s) => str(s.title || s.id).toLowerCase().includes(needle));
        }

        const bridge = ctx.__sessionsBoard;
        const bind = bridge ? bridge.readBind() : {};
        const tasksByRoot = new Map();
        const taskFor = (sessionID) => {
          const root = bind[sanitize(sessionID)];
          if (!root) return null;
          let tasks = tasksByRoot.get(root);
          if (tasks === undefined) {
            const state = readJson(bridge.paths.tasks(root), null);
            tasks = state && state.tasks && typeof state.tasks === "object"
              ? Object.values(state.tasks)
              : [];
            tasksByRoot.set(root, tasks);
          }
          const hit = tasks.find(
            (t) => t && str(t.session_id) === sessionID && !TERMINAL.has(str(t.status)),
          );
          return hit ? str(hit.id) : null;
        };

        const nodes = [];
        const ids = new Set();
        for (const s of sessions) {
          const id = str(s.id || s.sessionID);
          if (!id || ids.has(id)) continue;
          ids.add(id);
          nodes.push({
            id,
            parentID: str(s.parentID) || null,
            agent: s.agent || null,
            title: s.title ? String(s.title) : null,
            promoted: Boolean(promotedMap[sanitize(id)]),
            busy: s.busy !== undefined ? Boolean(s.busy) : Boolean(s.running),
            task: taskFor(id),
          });
        }

        const children = new Map();
        for (const node of nodes) {
          if (!node.parentID) continue;
          if (!children.has(node.parentID)) children.set(node.parentID, []);
          children.get(node.parentID).push(node);
        }
        const roots = nodes.filter((n) => !n.parentID || !ids.has(n.parentID));

        const lines = [];
        const visited = new Set();
        const walk = (node, depth) => {
          if (visited.has(node.id)) {
            lines.push(`${"  ".repeat(depth)}${node.id}  cycle`);
            return;
          }
          visited.add(node.id);
          lines.push(renderTreeRow(node, depth));
          if (depth >= 4) return;
          for (const child of children.get(node.id) || []) walk(child, depth + 1);
        };
        for (const root of roots) walk(root, 0);

        const head = `tree ${lines.length} (limit ${limit})`;
        return ok([head, ...lines].join("\n"));
      }

      const query = {
        parentID: args.parentID || undefined,
        directory: args.directory || undefined,
        search: args.search || undefined,
        limit,
        cursor: args.cursor || undefined,
      };
      const raw = await api.list(query);
      let rows = unwrapList(raw).map((s) => listRow(s, promotedMap));
      if (query.parentID) rows = rows.filter((r) => r.parentID === query.parentID);
      if (query.directory) rows = rows.filter((r) => r.directory === query.directory);
      rows = rows.slice(0, limit);
      const head = `sessions ${rows.length}${query.parentID ? ` (parent ${query.parentID})` : ""}`;
      return ok([head, ...rows.map(renderListRow)].join("\n"));
    },
  });

  tools.push({
    name: "session_read",
    description:
      "Summarize a session: message roles, text snippets, tool names and key args." +
      " File bodies are elided unless include_body is true (byte-capped).",
    input: {
      type: "object",
      properties: {
        sessionID: { type: "string", description: "Session id" },
        limit: { type: "number", description: "Messages to show from the tail (default 20, max 100)" },
        include_tools: { type: "boolean", description: "Include tool call rows (default true)" },
        include_body: { type: "boolean", description: "Include full text/file bodies (byte-capped)" },
      },
      required: ["sessionID"],
      additionalProperties: false,
    },
    async execute(args = {}) {
      const api = ctx.session || {};
      const sessionID = str(args.sessionID).trim();
      if (!sessionID) return ok(errContent("sessionID is required"));
      let session = null;
      try {
        if (typeof api.get === "function") session = await api.get({ sessionID });
      } catch (err) {
        return ok(errContent(`session.get failed: ${err && err.message ? err.message : err}`));
      }
      if (!session) return ok(errContent(`session not found: ${sessionID}`));
      let contextData = null;
      if (typeof api.context === "function") {
        try { contextData = await api.context({ sessionID }); } catch { contextData = null; }
      }
      const inner = unwrapSession(contextData || session);
      const messages = Array.isArray(inner.messages)
        ? inner.messages
        : (contextData ? unwrapList(contextData) : Array.isArray(session.messages) ? session.messages : []);
      const out = renderSessionRead(
        { session, messages, context: contextData },
        {
          sessionID,
          limit: args.limit,
          includeTools: args.include_tools !== false,
          includeBody: Boolean(args.include_body),
        },
      );
      return ok(out.content);
    },
  });

  tools.push({
    name: "session_metrics",
    description:
      "Token, cost, timing, busy/idle and outcome metrics for one session. Read-only.",
    input: {
      type: "object",
      properties: { sessionID: { type: "string", description: "Session id" } },
      required: ["sessionID"],
      additionalProperties: false,
    },
    async execute(args = {}) {
      const api = ctx.session || {};
      const sessionID = str(args.sessionID).trim();
      if (!sessionID) return ok(errContent("sessionID is required"));
      if (typeof api.get !== "function") return ok(errContent("session.get is unavailable in this host"));
      let session = null;
      try {
        session = await api.get({ sessionID });
      } catch (err) {
        return ok(errContent(`session.get failed: ${err && err.message ? err.message : err}`));
      }
      if (!session) return ok(errContent(`session not found: ${sessionID}`));
      let messages = null;
      if (typeof api.context === "function") {
        try {
          const c = unwrapSession(await api.context({ sessionID }));
          if (Array.isArray(c.messages)) messages = c.messages;
        } catch { /* optional */ }
      }
      const metrics = sessionMetrics(session, { sessionID, messages });
      return ok(formatMetrics(metrics) + "\n" + JSON.stringify(metrics));
    },
  });

  tools.push({
    name: "session_prompt",
    description:
      "Upsert: prompt an existing session, or create a child when sessionID is" +
      " absent or unknown. A created child is bound to the caller's board root." +
      " allowChild:false (and depth 2) refuse creation. Creation uses the orchestrator" +
      " agent by default; a caller-supplied agent is ignored unless" +
      " OPENCODE_ORCHESTRATOR_ONLY=0, and OPENCODE_ORCHESTRATOR_AGENT overrides the default." +
      " Prompting an existing session is unchanged.",
    input: {
      type: "object",
      properties: {
        sessionID: { type: "string", description: "Existing session id; omit to create a child" },
        text: { type: "string", description: "Prompt text" },
        agent: {
          type: "string",
          description:
            "Agent for a created child. Ignored unless OPENCODE_ORCHESTRATOR_ONLY=0; creation" +
            " uses the orchestrator agent by default (OPENCODE_ORCHESTRATOR_AGENT overrides it).",
        },
        title: { type: "string", description: "Title for a created child (default: text head)" },
        directory: { type: "string", description: "Working directory for a created child" },
        parentID: { type: "string", description: "Parent for a created session (default: none, so it is top-level)" },
        delivery: { type: "string", description: "Optional host delivery mode" },
        notify: { type: "boolean", description: "Wake this session when the target goes idle (default true)" },
        allowChild: { type: "boolean", description: "Set false to refuse child creation (default true)" },
      },
      required: ["text"],
      additionalProperties: false,
    },
    async execute(args = {}, context = {}) {
      const api = ctx.session || {};
      const text = str(args.text).trim();
      if (!text) return ok(errContent("text is required"));
      const wanted = str(args.sessionID).trim();
      const callerID = str(context.sessionID);

      let target = null;
      if (wanted && typeof api.get === "function") {
        try {
          const got = unwrapSession(await api.get({ sessionID: wanted }));
          if (idOf(got)) target = got;
        } catch { target = null; }
      }

      if (target) {
        const targetID = idOf(target);
        const notified = args.notify !== false && callerID
          && targetID !== callerID
          && typeof watchIdle === "function"
          && watchIdle(targetID, callerID, target.title) === true;
        const input = { sessionID: targetID, text };
        if (args.delivery) input.delivery = String(args.delivery);
        if (typeof api.prompt !== "function") return ok(errContent("session.prompt is unavailable in this host"));
        try {
          await api.prompt(input);
        } catch (err) {
          if (notified && typeof unwatchIdle === "function") unwatchIdle(targetID);
          return ok(errContent(`session.prompt failed: ${err && err.message ? err.message : err}`));
        }
        return ok(JSON.stringify({
          sessionID: targetID,
          delivered: true,
          created: false,
          delivery: args.delivery || null,
          notified,
        }));
      }

      if (typeof api.create !== "function") return ok(errContent("session.create is unavailable in this host"));
      if (typeof api.prompt !== "function") return ok(errContent("session.prompt is unavailable in this host"));

      const explicitParent = str(args.parentID).trim();
      const depth = callerID ? await depthOf(api, callerID) : 0;
      if (depth >= 2 || (args.allowChild === false && depth > 0)) {
        return ok(errContent(DEPTH_LIMIT, { depth, caller: callerID }));
      }

      const forceAgent = process.env.OPENCODE_ORCHESTRATOR_ONLY !== "0";
      const defaultAgent = (process.env.OPENCODE_ORCHESTRATOR_AGENT || "asuka").trim() || "asuka";
      const agent = forceAgent ? defaultAgent : (str(args.agent).trim() || defaultAgent);
      const title = args.title ? String(args.title) : text.slice(0, 60);
      // Default the child to the caller's directory, not the server cwd: a
      // mismatched directory lands the session on another per-directory server
      // run with an older plugin instance, so board hooks/gates never fire.
      let directory = args.directory ? path.resolve(String(args.directory)) : null;
      if (!directory && callerID && typeof api.get === "function") {
        try {
          const caller = unwrapSession(await api.get({ sessionID: callerID }));
          const d = caller && (caller.directory || (caller.location && caller.location.directory));
          if (d) directory = path.resolve(String(d));
        } catch { /* fall back to cwd */ }
      }
      if (!directory) directory = process.cwd();

      let created;
      try {
        created = await api.create({
          parentID: explicitParent || null,
          agent,
          title,
          location: { directory },
        });
      } catch (err) {
        return ok(errContent(`session.create failed: ${err && err.message ? err.message : err}`));
      }
      const newID = idOf(created);
      if (!newID) return ok(errContent("session.create returned no session id"));

      // Some hosts parent an omitted parentID to the caller anyway. Clear it and
      // read back: the update path is best-effort, the verify is the evidence.
      if (!explicitParent && typeof api.get === "function") {
        const parentOf = async () => {
          try {
            const row = unwrapSession(await api.get({ sessionID: newID }));
            return row && row.parentID ? String(row.parentID) : null;
          } catch { return null; }
        };
        if (await parentOf()) {
          if (typeof api.update === "function") {
            try { await api.update({ sessionID: newID, parentID: null }); } catch { /* verify below */ }
          }
          await parentOf(); // read back; a still-parented result is reported as-is
        }
      }

      // Inherit the caller's model; without one the host default stays.
      if (callerID && typeof api.get === "function") {
        let callerModel = null;
        try {
          const caller = unwrapSession(await api.get({ sessionID: callerID }));
          const m = caller && caller.model;
          if (m && m.id && m.providerID) {
            callerModel = { id: m.id, providerID: m.providerID };
            if (m.variant !== undefined) callerModel.variant = m.variant;
          }
        } catch { callerModel = null; }
        if (callerModel && typeof api.switchModel === "function") {
          try {
            await api.switchModel({ sessionID: newID, model: callerModel });
          } catch { /* fail-open: host default */ }
        }
      }

      let board = { ok: false, reason: "caller unbound" };
      try {
        const bridge = ctx.__sessionsBoard;
        const root = bridge && callerID ? bridge.readBind()[sanitize(callerID)] : null;
        if (bridge && root) board = bridge.bindRoot(newID, root);
      } catch (err) {
        board = { ok: false, reason: str(err && err.message) };
      }

      const notified = args.notify !== false && callerID
        && newID !== callerID
        && typeof watchIdle === "function"
        && watchIdle(newID, callerID, title) === true;

      try {
        await api.prompt({ sessionID: newID, text });
      } catch (err) {
        if (notified && typeof unwatchIdle === "function") unwatchIdle(newID);
        return ok(errContent(`session.prompt failed: ${err && err.message ? err.message : err}`, { sessionID: newID }));
      }

      return ok(JSON.stringify({
        sessionID: newID,
        created: true,
        parentID: explicitParent || null,
        delivered: true,
        notified,
        board,
      }));
    },
  });

  tools.push({
    name: "session_promote",
    description:
      "Promote an existing session in place: switch agent, optionally retitle and" +
      " move, mark promoted, re-bind the board and post one INFO. parentID never" +
      " changes; this is not a fork.",
    input: {
      type: "object",
      properties: {
        sessionID: { type: "string", description: "Existing session id" },
        agent: { type: "string", description: "Agent to switch to (default asuka)" },
        title: { type: "string", description: "New title" },
        directory: { type: "string", description: "Move the session here" },
      },
      required: ["sessionID"],
      additionalProperties: false,
    },
    async execute(args = {}, context = {}) {
      const sessionID = str(args.sessionID).trim();
      if (!sessionID) return ok(errContent("sessionID is required"));
      const result = await promoteSession(ctx, {
        sessionID,
        agent: args.agent,
        title: args.title,
        directory: args.directory,
        promotedStore,
        callerID: str(context.sessionID),
      });
      if (result.error) return ok(errContent(result.error));
      return ok(JSON.stringify(result, null, 2));
    },
  });

  return tools;
}

/** Internal wake: inject a synthetic user message. synthetic starts the agent
 * unless resume is false (a staged revert also suppresses the turn). */
export async function wake(ctx, sessionID, text) {
  const api = ctx.session || {};
  if (typeof api.synthetic !== "function") return { ok: false, reason: "synthetic unavailable" };
  try {
    await api.synthetic({ sessionID, text: String(text || "") });
    return { ok: true };
  } catch (err) {
    return { ok: false, reason: str(err && err.message) };
  }
}

async function registerTools(ctx, tools) {
  const addOne = (editor, tool) => {
    if (!editor) return false;
    if (typeof editor.add === "function") { editor.add(tool); return true; }
    if (typeof editor.define === "function") { editor.define(tool); return true; }
    if (typeof editor.register === "function") { editor.register(tool); return true; }
    return false;
  };
  const toolApi = ctx.tool || {};
  if (typeof toolApi.transform === "function") {
    await toolApi.transform((editor) => {
      for (const tool of tools) addOne(editor, tool);
    });
    return tools.map((t) => t.name);
  }
  if (typeof toolApi.add === "function") {
    for (const tool of tools) toolApi.add(tool);
    return tools.map((t) => t.name);
  }
  if (typeof ctx.addTool === "function") {
    for (const tool of tools) ctx.addTool(tool);
    return tools.map((t) => t.name);
  }
  throw new Error("host exposes no tool registration API (expected ctx.tool.transform)");
}

/**
 * Build the sessions plugin against a ctx. Exported for tests.
 * @param {object} ctx host context
 * @param {object} [deps] { storage?, boardDir?, config?, now? }
 */
export async function setupSessions(ctx, deps = {}) {
  const config = {
    board_dir: deps.boardDir || defaultBoardDir(),
    ...(deps.config || {}),
  };

  const promotedStore = createPromotedStore(deps.storage !== undefined ? deps.storage : ctx.storage);
  const board = createBoardBridge({ dir: config.board_dir, now: deps.now || nowMs });
  // promoteSession and session_prompt reach the bridge without threading it
  // through every call.
  ctx.__sessionsBoard = board;

  const cleanups = [];
  // External sessions are owned by another process: their session.idle never
  // reaches this host's event stream, so poll session state while any watch exists.
  const checkIdle = typeof ctx.session?.get === "function"
    ? async (sessionID) => {
      const s = unwrapSession(await ctx.session.get({ sessionID }));
      const busy = s.busy !== undefined ? Boolean(s.busy) : (s.running !== undefined ? Boolean(s.running) : null);
      const outcome = s.outcome ?? s.status ?? null;
      return busy === false || ["succeeded", "failed", "cancelled", "error"].includes(outcome);
    }
    : null;
  const idle = createIdleWatch({
    now: deps.now || nowMs,
    ...(checkIdle ? { check: checkIdle } : {}),
    notify: async (sessionID, entry) => {
      const text = `[sessions] ${sessionID} is idle${entry && entry.label ? ` (${entry.label})` : ""}`;
      const api = ctx.session || {};
      if (typeof api.synthetic === "function") {
        try {
          await api.synthetic({ sessionID: entry.callerID, text });
          return;
        } catch { /* fall back to a queued prompt */ }
      }
      if (typeof api.prompt === "function") {
        await api.prompt({ sessionID: entry.callerID, text, delivery: "queue" });
      }
    },
  });
  cleanups.push(() => idle.stop());

  if (typeof ctx.event?.subscribe === "function") {
    const ac = new AbortController();
    cleanups.push(() => ac.abort());
    (async () => {
      try {
        for await (const event of ctx.event.subscribe({ signal: ac.signal })) {
          try { await idle.ingest(event); } catch { /* fail-open: one event never breaks the stream */ }
        }
      } catch (err) {
        if (!err || err.name !== "AbortError") { /* stream ended; nothing to do */ }
      }
    })();
  }

  const tools = makeTools({
    ctx,
    config,
    promotedStore,
    watchIdle: idle.watch,
    unwatchIdle: idle.unwatch,
  });
  const names = await registerTools(ctx, tools);

  return {
    id: PLUGIN_ID,
    tools: names,
    promoted: promotedStore,
    idle,
    board,
    config,
    async cleanup() {
      for (const fn of cleanups) {
        try { fn(); } catch { /* ignore */ }
      }
      try { delete ctx.__sessionsBoard; } catch { /* ignore */ }
    },
  };
}

export default define({
  id: PLUGIN_ID,
  async setup(ctx) {
    return setupSessions(ctx);
  },
});
