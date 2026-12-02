// Leaf module (no imports) so hooks.js and tools/tasks.js can share the load
// time without a relative import cycle; parity.test.js forbids those.

// When the hooks module was last loaded. A board module can outlive edits to
// hooks.js (hot reload is not guaranteed); board_task_create compares this
// against the file mtime to warn that a restart is needed.
export let loadedAt = 0;

export function markLoaded() {
  loadedAt = Date.now();
}
