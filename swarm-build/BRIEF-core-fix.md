# lane-fix-core

Fix the 9 integration defects in the board core of C:\Users\Administrator\.config\opencode\swarm-build. You own src/*.js, test/*.test.js and the board package.json. Do not touch sessions/ or read-shell/.

Run `node --test test/store.test.js test/tasks.test.js test/tools.test.js test/hooks.test.js` at the end. All must pass.

## Defects (from integration reviewer, verify then fix)

1. BLOCKER root never resolved. src/admission.js:19-22 resolveRoot falls through to "main"; src/index.js:151 calls beforeTool(event) with no root, so tasks.admit("main",...) refuses every dispatch. Resolve the real root in the plugin from the bind store by event.sessionID (bind written by board_task_attach; inspect src/store.js for the bind API), then pass { ...event, root } into beforeTool. Keep config.root only as an explicit override.
2. BLOCKER worktrees API. src/worktrees.js:15-34,46-54 call ctx.worktree.create({name,from}) and remove/list without projectID. V2 requires projectID. Use `const projectID = config.projectID || ctx.location?.project?.id` and pass it to create/remove/list. Verify by reading the installed types under %TEMP%\ocplugin\package\dist\promise\worktree*.d.ts.
3. BLOCKER refusal channel. src/index.js:148-166 throws a bare Error from execute.before; a plain rejection ends the step. Use Tool.Error so the model sees the reason and continues. Runtime export: `import { Error as ToolError } from "@opencode/plugin/promise/tool"`. Verify the constructor signature in the bundled CLI at %APPDATA%\npm\node_modules\@opencode\cli before relying on it; if uncertain, read dist/promise/permission.d.ts:25 for the documented contract. Add a unit test that refusal carries a message.
4. MAJOR session.idle. src/index.js:226-243 subscribes events but never calls liveness.onSessionIdle. Call it when event.type === "session.idle" (await it).
5. BLOCKER liveness root. src/liveness.js:43-45,180 rootOf defaults to "main" and no per-session root is ever set. Resolve root at ingest (same bind lookup as 1) and store it on the record. All resolveTask/transition/postWarn use the record's root. config.root remains an override.
6. MAJOR attached flag. src/liveness.js:352-363 + src/tasks.js:103-128: task.attached does not exist; the fallback marks attached after any tool call. Set attached=true in TaskService.attach and read task.attached only. Remove the heuristic.
11. MAJOR attach permissions. src/tools.js:281-300 grants {action:"shell",resource:"*",effect:"allow"}. Remove the global shell grant; workers use read_shell. Keep only worktree write/read permissions the plan requires.
14. MAJOR snapshot seeding. src/index.js:214-218 + src/liveness.js:371-387: snapshot returns null until an event creates a record, so a freshly attached worker gets no board block; worktreeId is omitted. Seed a record from the task when attach succeeds (and when a task is bound), include worktreeId in snapshot and in the rendered board block.

## Packaging

Add C:\Users\Administrator\.config\opencode\swarm-build\package.json:
{"type":"module","exports":"./src/index.js","name":"board","version":"2.0.0"}
This file also covers test/*.test.js ESM loading.

## Constraints

- Keep the 14-tool surface and message schema unchanged.
- Keep tests deterministic; no real worktree or network calls.
- Report per-defect: fixed file:line, test proving it, anything left.