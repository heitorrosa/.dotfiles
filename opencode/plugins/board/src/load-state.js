// Leaf module (no imports) so hooks.js and tools/tasks.js can share the load
// time without a relative import cycle; parity.test.js forbids those.

// When the hooks module was last loaded. A board module can outlive edits to
// hooks.js (hot reload is not guaranteed); board_task_create compares this
// against the file mtime to warn that a restart is needed.
export let loadedAt = 0;

export function markLoaded() {
  loadedAt = Date.now();
}

// Production log locations. Tests point BOARD_*_LOG at a temp dir so their
// PIDs never append to the live logs.
export const DEFAULT_ADMISSION_LOG = "C:/Users/Administrator/.local/share/opencode/board/admission.log";
export const DEFAULT_HOOK_TRACE_LOG = "C:/Users/Administrator/.local/share/opencode/board/hook-trace.log";

export function admissionLogPath() {
  return process.env.BOARD_ADMISSION_LOG || DEFAULT_ADMISSION_LOG;
}

export function hookTraceLogPath() {
  return process.env.BOARD_HOOK_TRACE_LOG || DEFAULT_HOOK_TRACE_LOG;
}
