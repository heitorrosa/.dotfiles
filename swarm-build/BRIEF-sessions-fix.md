# lane-fix-sessions

Fix the 2 integration defects in C:\Users\Administrator\.config\opencode\swarm-build\sessions. You own sessions/** only. Do not touch src/, read-shell/, or the root package.json.

Run `node --test sessions/test/*.test.js` at the end. All must pass.

## Defects (verify then fix)

12. MAJOR sessions/index.js:103-110. The Windows fork fallback spawns opencode.cmd with shell:false; Node cannot execute .cmd that way, so it always fails. Resolve the real executable first: prefer an `.exe` (where.exe opencode / opencode.exe on PATH), else spawn via `cmd.exe /c "<path-to-opencode.cmd>" ...` with shell:false. Keep argv separate and quote only the cmd path.
13. MAJOR sessions/index.js:506-514,571-596. The fork hook receives the new sessionID, but forkEventIds treats it as the sourceID and looks for a non-existent newID, so auto-rebind never runs. Read the hook input contract in %TEMP%\ocplugin\package\dist\promise\session.d.ts (hook("fork")). Use the parent/source id available in the input, or `(await ctx.session.get({sessionID})).parentID` when the input is only the new id. Alias source and new ids, then run the same rebind path promoteFork uses. Explicit promoteFork (bridge set at sessions/index.js:563) must keep working.
Add a unit test for the input shape: one source id + one new id, asserting the alias map and the task session pointer both update once (no double rebind).

## Packaging

Add sessions/package.json: {"type":"module","name":"swarm-sessions","version":"2.0.0"}.

## Constraints

- No board data writes; sessions plugin owns only its pointer store.
- Fork must stay a copy: the source session is never marked moved or killed.
- Tests must not spawn a real opencode process.

Report per-defect: fixed file:line, test proving it, anything left.