// Tests for read-shell's policy/execution boundary. Pure imports, no
// @opencode/plugin, no real process is spawned.
import test from "node:test"
import assert from "node:assert/strict"
import {
  validateCommand,
  buildSpawnSpec,
  buildPowerShellScript,
  psQuote,
  resolvePowerShell,
  resetShellCache,
  resolveSessionDirectory,
  assertReadShellPermission,
  prepareReadShell,
  runReadShell,
  MAX_OUTPUT_BYTES,
} from "../allowlist.js"

// A child_process stand-in: emits close on the next tick with exit 0.
function fakeSpawn(record) {
  return (file, args, options) => {
    record.push({ file, args, options })
    const noop = () => {}
    const child = {
      stdout: { on: noop, setEncoding: noop },
      stderr: { on: noop, setEncoding: noop },
      kill: noop,
      on(event, fn) {
        if (event === "close") setImmediate(() => fn(0, null))
        return child
      },
    }
    return child
  }
}

// --- parser is the execution boundary ---------------------------------------

test("accepts an allowlisted PowerShell verb and rebuilds it as an argv script", () => {
  const parsed = validateCommand("Get-Content file.txt")
  assert.equal(parsed.ok, true)
  assert.equal(parsed.kind, "pwsh")
  const spec = buildSpawnSpec(parsed, process.cwd(), { shellPath: "pwsh" })
  assert.equal(spec.file, "pwsh")
  assert.deepEqual(spec.args.slice(0, 3), ["-NoProfile", "-NonInteractive", "-Command"])
  assert.equal(spec.args.length, 4, "the rebuilt script must be exactly one argv element")
  assert.equal(spec.args[3], "& 'Get-Content' 'file.txt'")
})

test("rejects a subexpression smuggled through parentheses", () => {
  for (const command of [
    "Get-Content (Remove-Item x -PassThru)",
    "Get-ChildItem (New-Item x)",
    "Test-Path (Remove-Item x)",
  ]) {
    const parsed = validateCommand(command)
    assert.equal(parsed.ok, false, `should reject: ${command}`)
    assert.match(parsed.reason, /metacharacter/i)
  }
})

test("rejects $() subexpression, arrays, splats and separators in argv", () => {
  const commands = [
    "Get-Content $(Remove-Item x)",
    "Get-ChildItem @(1,2)",
    "Get-Content x,y",
    "Get-Content x;Remove-Item y",
    "Get-Content @paths",
    "Get-Content {x}",
    "Get-Content [x]",
    "Get-Content $env:PATH",
    "Get-Content a`b",
    "Get-Content a>b",
    "Get-Content a&b",
  ]
  for (const command of commands) {
    const parsed = validateCommand(command)
    assert.equal(parsed.ok, false, `should reject: ${command}`)
  }
})

test("rejects a non-allowlisted verb as the first token", () => {
  const parsed = validateCommand("Remove-Item x")
  assert.equal(parsed.ok, false)
  assert.match(parsed.reason, /write verb|not in allowlist/)
  assert.throws(() => buildPowerShellScript(["Write-Output", "x"]), /not in allowlist/)
})

test("single-quotes and doubles embedded single quotes", () => {
  assert.equal(psQuote("it's"), "'it''s'")
  assert.equal(psQuote("plain"), "'plain'")
  assert.equal(psQuote(""), "''")
})

test("a quoted argument containing a single quote never escapes its quoting", () => {
  const parsed = validateCommand(`Get-Item "o'brien.txt"`)
  assert.equal(parsed.ok, true)
  assert.deepEqual(parsed.argv, ["Get-Item", "o'brien.txt"])
  assert.equal(buildPowerShellScript(parsed.argv), "& 'Get-Item' 'o''brien.txt'")
})

test("native binaries keep their argv and never get a rebuilt script", () => {
  const git = validateCommand("git log --oneline -5")
  assert.equal(git.ok, true)
  const spec = buildSpawnSpec(git, process.cwd())
  assert.deepEqual(spec.args, ["log", "--oneline", "-5"])
  assert.equal(spec.script, undefined)

  const rg = validateCommand("rg TODO .")
  assert.equal(rg.ok, true)
  assert.deepEqual(buildSpawnSpec(rg, process.cwd()).args, ["TODO", "."])

  const node = validateCommand("node --check index.js")
  assert.equal(node.ok, true)
  assert.deepEqual(buildSpawnSpec(node, process.cwd()).args, ["--check", "index.js"])
})

test("rejects before any process is spawned", async () => {
  const calls = []
  const result = await runReadShell(
    { command: "Get-Content (Remove-Item x -PassThru)" },
    { baseDir: process.cwd(), spawn: fakeSpawn(calls) },
  )
  assert.equal(result.ok, false)
  assert.equal(calls.length, 0)
})

test("spawns with shell:false and the rebuilt script as one argv element", async () => {
  const calls = []
  const result = await runReadShell(
    { command: "Get-ChildItem ." },
    { baseDir: process.cwd(), spawn: fakeSpawn(calls), shellPath: "pwsh" },
  )
  assert.equal(result.ok, true)
  assert.equal(calls.length, 1)
  assert.equal(calls[0].options.shell, false)
  assert.equal(calls[0].file, "pwsh")
  assert.equal(calls[0].args[3], "& 'Get-ChildItem' '.'")
  assert.equal(result.spawn.shell, false)
  assert.ok(Buffer.byteLength(result.stdout) <= MAX_OUTPUT_BYTES)
})

// --- interpreter probe ------------------------------------------------------

test("probes once, prefers pwsh, falls back to powershell.exe", () => {
  resetShellCache()
  const windows = { platform: "win32", env: {} }
  const pwshPath = "C:\\Program Files\\PowerShell\\7\\pwsh.exe"
  const legacyPath = "C:\\Windows\\System32\\WindowsPowerShell\\v1.0\\powershell.exe"

  assert.equal(resolvePowerShell({ ...windows, exists: (p) => p === pwshPath }), pwshPath)

  resetShellCache()
  assert.equal(resolvePowerShell({ ...windows, exists: (p) => p === legacyPath }), legacyPath)

  resetShellCache()
  const fallback = resolvePowerShell({ ...windows, exists: () => false })
  assert.equal(fallback, "powershell.exe")
  // Cached: a different probe result must not change the decision.
  assert.equal(resolvePowerShell({ ...windows, exists: (p) => p === pwshPath }), fallback)
  resetShellCache()
})

// --- session directory (defect 9) -------------------------------------------

test("resolves the base dir from the session, never from the server cwd", async () => {
  const dir = await resolveSessionDirectory(
    { session: { async get({ sessionID }) { assert.equal(sessionID, "ses_1"); return { directory: "C:\\work" } } } },
    "ses_1",
  )
  assert.deepEqual(dir, { ok: true, directory: "C:\\work" })
})

test("unwraps a {data:{directory}} host response", async () => {
  const dir = await resolveSessionDirectory(
    { session: { async get() { return { data: { directory: "C:\\work" } } } } },
    "ses_1",
  )
  assert.deepEqual(dir, { ok: true, directory: "C:\\work" })

  const ctx = {
    session: { async get() { return { data: { directory: "C:\\work" } } } },
    permission: { async assert() {} },
  }
  const gate = await prepareReadShell(ctx, { command: "Get-ChildItem" }, { sessionID: "ses_1" })
  assert.equal(gate.ok, true)
  assert.equal(gate.baseDir, "C:\\work")
})

test("refuses when the session lookup fails or has no directory", async () => {
  const throwing = { session: { async get() { throw new Error("gone") } } }
  const a = await resolveSessionDirectory(throwing, "ses_1")
  assert.equal(a.ok, false)
  assert.match(a.reason, /session lookup failed: gone/)

  const noDir = { session: { async get() { return { directory: null } } } }
  const noDirResult = await resolveSessionDirectory(noDir, "ses_1")
  assert.equal(noDirResult.ok, false)
  assert.match(noDirResult.reason, /session has no directory \(keys: directory\)/)

  assert.equal((await resolveSessionDirectory({}, "ses_1")).ok, false)
  assert.equal((await resolveSessionDirectory({ session: {} }, "ses_1")).ok, false)
  assert.equal((await resolveSessionDirectory({}, undefined)).ok, false)
})

test("probes the V2 shapes: directory, location.directory, info.*", async () => {
  const make = (session) => ({ session: { async get() { return session } } })
  assert.deepEqual(
    await resolveSessionDirectory(make({ directory: "C:\\a" }), "ses_1"),
    { ok: true, directory: "C:\\a" },
  )
  assert.deepEqual(
    await resolveSessionDirectory(make({ location: { directory: "C:\\b" } }), "ses_1"),
    { ok: true, directory: "C:\\b" },
  )
  assert.deepEqual(
    await resolveSessionDirectory(make({ info: { location: { directory: "C:\\c" } } }), "ses_1"),
    { ok: true, directory: "C:\\c" },
  )
  assert.deepEqual(
    await resolveSessionDirectory(make({ info: { directory: "C:\\d" } }), "ses_1"),
    { ok: true, directory: "C:\\d" },
  )
  // A real top-level directory wins over the nested fallbacks.
  assert.deepEqual(
    await resolveSessionDirectory(
      make({ directory: "C:\\top", location: { directory: "C:\\nested" } }),
      "ses_1",
    ),
    { ok: true, directory: "C:\\top" },
  )
})

test("names the session keys when no directory shape matches", async () => {
  const ctx = {
    session: { async get() { return { id: "ses_1", title: "t", location: {} } } },
  }
  const dir = await resolveSessionDirectory(ctx, "ses_1")
  assert.equal(dir.ok, false)
  assert.match(dir.reason, /session has no directory \(keys: id,title,location\)/)
})

test("prepareReadShell refuses a missing directory before any permission call", async () => {
  let asserted = false
  const ctx = {
    session: { async get() { return {} } },
    permission: { async assert() { asserted = true } },
  }
  const gate = await prepareReadShell(ctx, { command: "Get-ChildItem" }, { sessionID: "ses_1" })
  assert.equal(gate.ok, false)
  assert.equal(asserted, false)
})

// --- permission (defect 8) --------------------------------------------------

test("asserts the V2 permission shape {sessionID, action, resources}", async () => {
  const seen = []
  const ctx = { permission: { async assert(input) { seen.push(input) } } }
  const gate = await prepareReadShell(ctx, {}, { sessionID: "ses_1" })
  assert.equal(gate.ok, false) // no session directory in this fake
  const ctx2 = {
    session: { async get() { return { directory: "C:\\work" } } },
    permission: { async assert(input) { seen.push(input) } },
  }
  const ok = await prepareReadShell(ctx2, {}, { sessionID: "ses_1" })
  assert.equal(ok.ok, true)
  assert.deepEqual(seen.at(-1), {
    sessionID: "ses_1",
    action: "read_shell",
    resources: ["C:\\work"],
  })
})

test("a permission deny propagates and never becomes a success", async () => {
  const ctx = {
    session: { async get() { return { directory: "C:\\work" } } },
    permission: { async assert() { throw new Error("denied by policy") } },
  }
  await assert.rejects(
    () => prepareReadShell(ctx, {}, { sessionID: "ses_1" }),
    /denied by policy/,
  )
  await assert.rejects(
    () => assertReadShellPermission(ctx, { sessionID: "ses_1", resource: "C:\\work" }),
    /denied by policy/,
  )
})

test("skips the assert only when the host has no permission API", async () => {
  const gate = await assertReadShellPermission({}, { sessionID: "ses_1", resource: "x" })
  assert.deepEqual(gate, { ok: true, skipped: true })
  const gate2 = await assertReadShellPermission({ permission: {} }, { sessionID: "ses_1" })
  assert.deepEqual(gate2, { ok: true, skipped: true })
})
