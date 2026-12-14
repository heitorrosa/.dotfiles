# reload plugin

A tiny OpenCode plugin that restarts the OpenCode service from inside a tool
call, without killing the session that asked for it.

- `package.json` — ESM package, `exports: ./src/index.js`.
- `src/index.js` — the plugin: registers the `reload` tool and spawns the
  detached restart child.

## What it is

`src/index.js` defines a plugin (`id: "reload"`) whose `setup` adds one tool,
`reload`:

> Restart the OpenCode service. The call returns immediately; the restart runs
> in a detached process after ~3 seconds.

The tool takes no input and returns JSON:
`{ ok: true, scheduled: "opencode service restart in ~3 s (detached)" }`, or
`{ ok: false, skipped: "a reload was already scheduled within the last 30 s" }`.

## Detached restart design

The restart must not run in this process: stopping the service would kill the
session executing the call. So the tool spawns a fully detached, hidden child
(`spawnDetached`, exported for tests) that sleeps ~3 s and then runs:

```
opencode service restart
```

The child is plain Node (`node -e "<script>"`) with `detached: true`,
`stdio: "ignore"`, `windowsHide: true`, and `child.unref()`; the tool returns at
once. On Windows the restart goes through `shell: true` so `opencode.cmd`
resolves.

## Cooldown

A single lock file guards against double restarts:

```
%TEMP%/opencode-reload.lock
```

`%TEMP%` is `os.tmpdir()`. On a reload request the tool writes the current
timestamp to the lock; a second request within 30 s (`GUARD_MS = 30_000`, read
from the lock file's mtime) is skipped.

## Windows commands

- The tool schedules: `opencode service restart` (after ~3 s, detached).
- Inspect the cooldown lock:
  `Get-Item "$env:TEMP\opencode-reload.lock" | Select-Object LastWriteTime`
- Clear the cooldown early: `Remove-Item "$env:TEMP\opencode-reload.lock"`

## Testing detachment

A test must not run the real restart. Instead it calls the exported
`spawnDetached(script)` with a harmless marker script, for example:

```js
spawnDetached(`require("node:fs").writeFileSync(${JSON.stringify(marker)}, "ok")`);
```

After the test waits past the child's delay, the marker file exists, proving
the child ran detached from the test process. The real reload must never be
triggered from a test: it would restart the service, kill the test run, and
leave the suite half-executed.
