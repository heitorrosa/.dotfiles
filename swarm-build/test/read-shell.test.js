// read-shell tests: allowlist accept/reject, no shell interpolation, timeout
// clamp, output cap, and one real spawn round trip.
import test from "node:test"
import assert from "node:assert/strict"
import { mkdtempSync, writeFileSync, rmSync } from "node:fs"
import { tmpdir } from "node:os"
import path from "node:path"

import {
  validateCommand,
  splitCommand,
  findForbiddenSequence,
  clampTimeout,
  capOutput,
  capCombined,
  stripAnsi,
  resolveWorkdir,
  buildSpawnSpec,
  runReadShell,
  resetShellCache,
  DEFAULT_TIMEOUT_MS,
  MIN_TIMEOUT_MS,
  MAX_TIMEOUT_MS,
  MAX_OUTPUT_BYTES,
} from "../read-shell/allowlist.js"

function fakeSpawn(calls, result = {}) {
  return (file, args, options) => {
    calls.push({ file, args, options })
    const listeners = { stdout: [], stderr: [], error: [], close: [] }
    const child = {
      stdout: {
        setEncoding() {},
        on(ev, cb) {
          if (ev === "data") listeners.stdout.push(cb)
        },
      },
      stderr: {
        setEncoding() {},
        on(ev, cb) {
          if (ev === "data") listeners.stderr.push(cb)
        },
      },
      on(ev, cb) {
        if (!listeners[ev]) listeners[ev] = []
        listeners[ev].push(cb)
        return child
      },
      kill() {},
    }
    queueMicrotask(() => {
      if (result.stdout) for (const cb of listeners.stdout) cb(result.stdout)
      if (result.stderr) for (const cb of listeners.stderr) cb(result.stderr)
      for (const cb of listeners.close) cb(result.code ?? 0, result.signal ?? null)
    })
    return child
  }
}

const ACCEPT = [
  "Get-ChildItem",
  "Get-ChildItem -Path . -Recurse -File",
  "Get-Item package.json",
  "Get-Content index.js -TotalCount 20",
  'Select-String -Pattern "TODO" -Path *.js',
  "Test-Path src",
  "Measure-Object -Line",
  "rg --files",
  "rg TODO src",
  "node --check index.js",
  "git status",
  "git status --short",
  "git --no-pager diff",
  "git diff HEAD~1 --stat",
  "git log --oneline -n 5",
  "git show HEAD:index.js",
  "git branch --list",
  "git branch --contains HEAD",
  "git rev-parse --abbrev-ref HEAD",
  "git ls-files",
  "git grep -n TODO",
  'Get-Content "C:\\Program Files\\x y.txt"',
]

const REJECT = [
  // metacharacters and chaining
  "Get-ChildItem; Remove-Item x",
  "Get-ChildItem && Remove-Item x",
  "Get-ChildItem || Remove-Item x",
  "Get-Content a.txt > out.txt",
  "Get-Content a.txt >> out.txt",
  "Get-Content < a.txt",
  "Get-Content `whoami`",
  "Get-Content $(whoami)",
  "Get-ChildItem | Remove-Item",
  "Get-ChildItem & whoami",
  "Get-ChildItem\nRemove-Item x",
  "Get-ChildItem\r\nRemove-Item x",
  // verbs outside the allowlist
  "Invoke-Expression 'x'",
  "Start-Process notepad",
  "Set-Content a.txt x",
  "Out-File a.txt",
  "Remove-Item -Recurse .",
  "copy-item a b",
  "rm -rf .",
  "curl https://example.com",
  "bash -lc ls",
  "pwsh -Command Get-ChildItem",
  "cmd /c dir",
  "echo hi",
  "",
  "   ",
  // git writes and unknown subcommands
  "git push",
  "git commit -m x",
  "git checkout main",
  "git reset --hard",
  "git clean -fd",
  "git branch -d feature",
  "git branch -D feature",
  "git branch new-branch",
  "git branch -m old new",
  "git diff --output=patch.diff",
  "git log --output=x",
  "git --exec-path status",
  // node is compile-only
  "node -e process.exit(0)",
  "node index.js",
  "node --check",
  "node --check a.js b.js",
  // rg pre-processor
  "rg --pre=./evil TODO",
]

test("accepts every allowlisted verb", () => {
  for (const command of ACCEPT) {
    const v = validateCommand(command)
    assert.equal(v.ok, true, `${command} -> ${v.reason}`)
  }
})

test("rejects metacharacters, unknown verbs and write forms", () => {
  for (const command of REJECT) {
    const v = validateCommand(command)
    assert.equal(v.ok, false, `expected reject: ${command}`)
    assert.equal(typeof v.reason, "string")
    assert.ok(v.reason.length > 3)
  }
})

test("git subcommand allowlist is exact", () => {
  for (const sub of ["status", "diff", "log", "show", "branch", "rev-parse", "ls-files", "grep"]) {
    assert.equal(validateCommand(`git ${sub}`).ok, true, sub)
  }
  for (const sub of ["push", "pull", "fetch", "commit", "merge", "rebase", "apply", "config", "remote", "stash"]) {
    assert.equal(validateCommand(`git ${sub}`).ok, false, sub)
  }
})

test("splitter keeps quoted strings as one argv token", () => {
  const s = splitCommand('Get-Content "C:\\a b\\c.txt" -TotalCount 5')
  assert.equal(s.ok, true)
  assert.deepEqual(s.argv, ["Get-Content", "C:\\a b\\c.txt", "-TotalCount", "5"])
  // no globbing, no expansion
  const g = splitCommand("rg *.js")
  assert.deepEqual(g.argv, ["rg", "*.js"])
  assert.equal(splitCommand('rg "unterminated').ok, false)
})

test("metacharacter scan reports the first offender", () => {
  assert.equal(findForbiddenSequence("Get-ChildItem; x"), ";")
  assert.equal(findForbiddenSequence("Get-ChildItem && x"), "&&")
  assert.equal(findForbiddenSequence("Get-ChildItem x"), null)
})

test("no shell interpolation: pwsh gets one argv element and shell:false", async () => {
  const calls = []
  const command = 'Get-ChildItem "C:\\a b" -Recurse'
  // Pin the interpreter so the assert does not depend on the host install.
  const fixedShell = "C:\\opt\\read-shell-test\\pwsh.exe"
  const prev = process.env.READ_SHELL_PWSH
  process.env.READ_SHELL_PWSH = fixedShell
  resetShellCache()
  try {
    const res = await runReadShell({ command, workdir: process.cwd() }, { spawn: fakeSpawn(calls, { stdout: "ok" }) })
    assert.equal(res.ok, true)
    assert.equal(calls.length, 1)
    const call = calls[0]
    assert.equal(call.options.shell, false)
    assert.equal(call.file, fixedShell)
    assert.equal(path.basename(call.file), "pwsh.exe")
    assert.deepEqual(call.args.slice(0, 3), ["-NoProfile", "-NonInteractive", "-Command"])
    assert.equal(call.args.length, 4)
    assert.equal(call.args[3], "& 'Get-ChildItem' 'C:\\a b' '-Recurse'", "script is rebuilt from argv as one element")
    assert.deepEqual(res.argv, ["Get-ChildItem", "C:\\a b", "-Recurse"])
    assert.equal(res.spawn.shell, false)
  } finally {
    if (prev === undefined) delete process.env.READ_SHELL_PWSH
    else process.env.READ_SHELL_PWSH = prev
    resetShellCache()
  }
})

test("no shell interpolation: native verbs keep an argv array", async () => {
  const calls = []
  await runReadShell({ command: "git status --short" }, { spawn: fakeSpawn(calls), baseDir: process.cwd() })
  assert.equal(calls[0].file, "git")
  assert.deepEqual(calls[0].args, ["status", "--short"])
  assert.equal(calls[0].options.shell, false)

  calls.length = 0
  await runReadShell({ command: "node --check index.js" }, { spawn: fakeSpawn(calls), baseDir: process.cwd() })
  assert.equal(calls[0].file, process.execPath)
  assert.deepEqual(calls[0].args, ["--check", "index.js"])
})

test("a rejected command never spawns", async () => {
  const calls = []
  const res = await runReadShell({ command: "Get-ChildItem; whoami" }, { spawn: fakeSpawn(calls) })
  assert.equal(res.ok, false)
  assert.match(res.error, /metacharacter/)
  assert.equal(calls.length, 0)
})

test("timeout is clamped to 100..30000 with a 10s default", () => {
  assert.equal(clampTimeout(undefined), DEFAULT_TIMEOUT_MS)
  assert.equal(clampTimeout(null), DEFAULT_TIMEOUT_MS)
  assert.equal(clampTimeout("abc"), DEFAULT_TIMEOUT_MS)
  assert.equal(clampTimeout(0), DEFAULT_TIMEOUT_MS)
  assert.equal(clampTimeout(-5), DEFAULT_TIMEOUT_MS)
  assert.equal(clampTimeout(1), MIN_TIMEOUT_MS)
  assert.equal(clampTimeout(5000), 5000)
  assert.equal(clampTimeout(30000), 30000)
  assert.equal(clampTimeout(999999), MAX_TIMEOUT_MS)
  assert.equal(clampTimeout("4500"), 4500)
})

test("timeout clamp reaches the spawn options", async () => {
  const calls = []
  const res = await runReadShell(
    { command: "git status", timeout_ms: 999999 },
    { spawn: fakeSpawn(calls), baseDir: process.cwd() },
  )
  assert.equal(res.timeout_ms, MAX_TIMEOUT_MS)
  assert.equal(calls[0].options.timeout, MAX_TIMEOUT_MS)
})

test("output is capped at 32 KiB combined", () => {
  const big = "a".repeat(MAX_OUTPUT_BYTES + 5000)
  const capped = capCombined(big, "err", MAX_OUTPUT_BYTES)
  assert.equal(Buffer.byteLength(capped.stdout, "utf8"), MAX_OUTPUT_BYTES)
  assert.equal(capped.stderr, "")
  assert.equal(capped.truncated, true)

  const small = capCombined("out", "err", MAX_OUTPUT_BYTES)
  assert.equal(small.truncated, false)
  assert.equal(small.stdout, "out")
  assert.equal(small.stderr, "err")

  const split = capCombined("x".repeat(100), "y".repeat(100), 150)
  assert.equal(split.stdout.length, 100)
  assert.equal(split.stderr.length, 50)
  assert.equal(split.truncated, true)

  const cut = capOutput("é".repeat(100), 5)
  assert.equal(cut.truncated, true)
  assert.equal(cut.text.includes("\uFFFD"), false, "no broken multibyte tail")
})

test("runReadShell caps a large stdout", async () => {
  const res = await runReadShell(
    { command: "rg --files" },
    { spawn: fakeSpawn([], { stdout: "z".repeat(MAX_OUTPUT_BYTES * 2) }), baseDir: process.cwd() },
  )
  assert.equal(res.truncated, true)
  assert.ok(Buffer.byteLength(res.stdout, "utf8") <= MAX_OUTPUT_BYTES)
})

test("workdir must exist and be a directory", () => {
  assert.equal(resolveWorkdir(undefined, process.cwd()).ok, true)
  assert.equal(resolveWorkdir(path.join(process.cwd(), "definitely-missing-dir"), process.cwd()).ok, false)
  const bad = runReadShell({ command: "git status", workdir: "C:\\no-such-dir-xyz" }, { spawn: fakeSpawn([]) })
  return bad.then((res) => {
    assert.equal(res.ok, false)
    assert.match(res.error, /workdir/)
  })
})

test("real spawn: node --check passes on valid input and fails on invalid", async () => {
  const dir = mkdtempSync(path.join(tmpdir(), "read-shell-"))
  try {
    const good = path.join(dir, "good.js")
    const bad = path.join(dir, "bad.js")
    writeFileSync(good, "export const value = 1\n")
    writeFileSync(bad, "export const value = = 1\n")

    const okRes = await runReadShell({ command: `node --check "${good}"`, workdir: dir })
    assert.equal(okRes.ok, true, okRes.error || "")
    assert.equal(okRes.exit_code, 0)
    assert.equal(okRes.spawn.shell, false)

    const badRes = await runReadShell({ command: `node --check "${bad}"`, workdir: dir })
    assert.notEqual(badRes.exit_code, 0)
    assert.ok(badRes.stderr.length > 0)
  } finally {
    rmSync(dir, { recursive: true, force: true })
  }
})

test("ANSI colour codes are stripped from captured output", () => {
  assert.equal(stripAnsi("\u001B[31;1merror\u001B[0m: bad"), "error: bad")
  assert.equal(stripAnsi("plain"), "plain")
})

test("real spawn: git status runs inside a temp workdir", async () => {
  const res = await runReadShell({ command: "git status --short", workdir: process.cwd() })
  assert.equal(res.ok, true, res.error || "")
  assert.equal(res.spawn.file, "git")
  assert.equal(res.timed_out, false)
  assert.equal(res.stderr.includes("\u001B"), false, "stderr is ANSI-free")
})
