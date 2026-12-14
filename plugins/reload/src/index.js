// reload — restart the OpenCode service from inside a tool call.
//
// The restart must not run in this process: stopping the service would kill
// the session executing the call. So we spawn a fully detached, hidden child
// that sleeps ~3 s and then runs `opencode service restart` (the service has a
// single restart subcommand), unref it, and return at once.

import { spawn } from "node:child_process";
import { statSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

const RESTART = "opencode service restart";
const GUARD_MS = 30_000;
const LOCK = join(tmpdir(), "opencode-reload.lock");

// The child is plain Node: sleep, then restart the service through the shell
// that resolves `opencode.cmd` on Windows.
const CHILD_SCRIPT = `
setTimeout(() => {
  require("node:child_process").spawnSync(${JSON.stringify(RESTART)}, {
    shell: true,
    stdio: "ignore",
    windowsHide: true,
  });
}, 3000);
`;

let PluginApi = null;
try {
  const mod = await import("@opencode/plugin");
  PluginApi = (mod && (mod.Plugin || mod.default)) || null;
} catch {
  // Tests import this module without the host package.
}

function define(spec) {
  if (PluginApi && typeof PluginApi.define === "function") return PluginApi.define(spec);
  return spec;
}

// Exported so a test can prove detachment with a harmless marker script.
export function spawnDetached(script) {
  const node = /node(\.exe)?$/i.test(process.execPath) ? process.execPath : "node";
  const child = spawn(node, ["-e", script], {
    detached: true,
    stdio: "ignore",
    windowsHide: true,
  });
  child.unref();
}

function guardActive(now) {
  try {
    return now - statSync(LOCK).mtimeMs < GUARD_MS;
  } catch {
    return false;
  }
}

export default define({
  id: "reload",
  async setup(ctx) {
    await ctx.tool.transform((editor) => {
      editor.add({
        name: "reload",
        description:
          "Restart the OpenCode service. The call returns immediately; the restart runs in a detached process after ~3 seconds.",
        input: { type: "object", properties: {}, additionalProperties: false },
        async execute() {
          const now = Date.now();
          if (guardActive(now)) {
            return {
              content: JSON.stringify({
                ok: false,
                skipped: "a reload was already scheduled within the last 30 s",
              }),
            };
          }
          writeFileSync(LOCK, String(now));
          spawnDetached(CHILD_SCRIPT);
          return {
            content: JSON.stringify({
              ok: true,
              scheduled: `${RESTART} in ~3 s (detached)`,
            }),
          };
        },
      });
    });
  },
});
