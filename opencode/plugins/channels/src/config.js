// Channels config: defaults, then ../config.json, then ctx.options, then env.
import fs from "node:fs";
import os from "node:os";
import path from "node:path";

export const DEFAULT_CONFIG = {
  rate_limit_per_min: 30,
  rate_limit_burst: 5,
  wake_floor_ms: 60000,
  wake_state_path: null,
  outbox_poll_ms: 500,
  nudge_after_ms: 600000,
  mention_gate: true,
  mention_ack: true,
  mirror_channel: null,
};

const NUMERIC = [
  "rate_limit_per_min",
  "rate_limit_burst",
  "wake_floor_ms",
  "outbox_poll_ms",
  "nudge_after_ms",
];

function readConfigFile() {
  try {
    const parsed = JSON.parse(fs.readFileSync(new URL("../config.json", import.meta.url), "utf8"));
    if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) return {};
    return parsed;
  } catch (e) {
    if (e && e.code !== "ENOENT") console.log("[channels] ignoring config.json:", String((e && e.message) || e));
    return {};
  }
}

export function defaultChannelsDir() {
  return path.join(os.homedir(), ".local", "share", "opencode", "channels");
}

export function loadConfig(ctx) {
  const options = ctx && ctx.options && typeof ctx.options === "object" ? ctx.options : {};
  const merged = { ...DEFAULT_CONFIG, ...readConfigFile(), ...options };
  for (const key of NUMERIC) {
    const n = Number(merged[key]);
    merged[key] = Number.isFinite(n) && n >= 0 ? n : DEFAULT_CONFIG[key];
  }
  merged.channels_dir =
    process.env.OPENCODE_CHANNELS_DIR ||
    process.env.CHANNELS_DIR ||
    options.channels_dir ||
    merged.channels_dir ||
    defaultChannelsDir();
  return merged;
}
