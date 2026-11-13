# lane-fix-shell

Fix the 3 integration defects in C:\Users\Administrator\.config\opencode\swarm-build\read-shell. You own read-shell/** only. Do not touch src/, sessions/, or the root package.json.

Run `node --test read-shell/test/*.test.js` at the end. All must pass.

## Defects (verify then fix)

7. BLOCKER/security allowlist.js:343-352,220-222. PowerShell verbs are passed to `pwsh -Command` as a raw string, so the parser is not the execution boundary: `Get-Content (Remove-Item x -PassThru)` validates today. Rebuild the -Command string from the validated argv inside allowlist.js:
   - reject any argv token containing ( ) { } [ ] @ , ` ; | & > < $ or newline
   - single-quote every argument with PowerShell escaping (`'` -> `''`); emit `& '<verb>' '<arg>' ...`
   - only allowlisted verbs may be the first argv token
   Also spawn powershell.exe when pwsh is absent: probe once (fs.existsSync on common paths or try spawn and fall back on ENOENT), cache the decision, never spawn both.
   Keep shell:false and pass the rebuilt script as one argv element after -Command.
8. MAJOR index.js:25-37 permission.assert shape is wrong and the failure is swallowed as fail-open. Use the V2 shape ({ sessionID, action, resources: [...] }, verify in %TEMP%\ocplugin\package\dist\promise\permission.d.ts), and let a deny propagate as Tool.Error instead of returning success.
9. MAJOR index.js:69 uses context.directory, which V2 ToolContext does not have. Resolve the base dir with `(await ctx.session.get({ sessionID: context.sessionID })).directory`. If that fails, refuse the call; do not silently use the server cwd.

## Packaging

Add read-shell/package.json: {"type":"module","name":"read-shell","version":"2.0.0"}.

## Constraints

- read_shell stays read-only. Never grant shell, write or edit.
- The parser must reject before any process spawn.
- Add tests for: injection attempts through parentheses/subexpression, quoted argument with a single quote, missing directory resolution, permission deny path.

Report per-defect: fixed file:line, test proving it, anything left.