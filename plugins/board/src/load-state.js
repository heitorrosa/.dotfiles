// Leaf module (only node: imports) so hooks.js and tools/tasks.js can share the
// load time without a relative import cycle; parity.test.js forbids those.

import fs from "node:fs";
import path from "node:path";

// When the hooks module was last loaded. A board module can outlive edits to
// hooks.js (hot reload is not guaranteed); board_task_create compares this
// against the file mtime to warn that a restart is needed.
export let loadedAt = 0;

export function markLoaded() {
  loadedAt = Date.now();
}

// Production log locations. Tests point BOARD_*_LOG at a temp dir so their
// PIDs never append to the live logs. Kept as forward-slash literals so the
// default path string is stable across platforms.
export const DEFAULT_LOG_DIR = "C:/Users/Administrator/.local/share/opencode/board";
export const DEFAULT_MAX_LOG_BYTES = 1024 * 1024;
export const DEFAULT_ADMISSION_LOG = DEFAULT_LOG_DIR + "/admission.log";
export const DEFAULT_HOOK_TRACE_LOG = DEFAULT_LOG_DIR + "/hook-trace.log";

// A configured log_dir wins over the production default; file names are fixed.
export function logPath(name, config) {
  const dir = config && config.log_dir ? String(config.log_dir) : DEFAULT_LOG_DIR;
  return path.join(dir, name);
}

export function admissionLogPath(config) {
  if (process.env.BOARD_ADMISSION_LOG) return process.env.BOARD_ADMISSION_LOG;
  if (config && config.log_dir) return path.join(String(config.log_dir), "admission.log");
  return DEFAULT_ADMISSION_LOG;
}

export function hookTraceLogPath(config) {
  if (process.env.BOARD_HOOK_TRACE_LOG) return process.env.BOARD_HOOK_TRACE_LOG;
  if (config && config.log_dir) return path.join(String(config.log_dir), "hook-trace.log");
  return DEFAULT_HOOK_TRACE_LOG;
}

// Fail-open append with one-file rotation: when the log would exceed the cap,
// rename it to <name>.1 (replacing an older .1) and start fresh. Never throws
// into the hook path.
export function appendLog(file, text, maxBytes) {
  try {
    const limit = Number(maxBytes) > 0 ? Number(maxBytes) : DEFAULT_MAX_LOG_BYTES;
    const incoming = Buffer.byteLength(String(text));
    let size = 0;
    try {
      size = fs.statSync(file).size;
    } catch {
      size = 0;
    }
    if (size > 0 && size + incoming > limit) {
      const previous = file + ".1";
      try {
        fs.rmSync(previous, { force: true });
      } catch {
        /* best effort: rename below still tries */
      }
      try {
        fs.renameSync(file, previous);
      } catch {
        /* a locked/absent log must not stop the append below */
      }
    }
    fs.appendFileSync(file, String(text));
  } catch {
    /* logging must never break the hook */
  }
}
