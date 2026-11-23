// Functional selftest for bladebro-minimize v3 (event-hook driven). Spawns a
// visible GUI window via charmap.exe (a classic Win32 exe available on this
// host, whose spawned PID owns a top-level window deterministically). Exercises
// three phases: one-shot minimize, poll backstop restore/re-minimize, and the
// FULL v3 production MINIMIZE_PS (WinEvent hook + message pump) restore/re-minimize.
// Exits 0 only if all phases pass. charmap and every pwsh we start are killed in
// finally; NO Thorium process is ever touched.

import fs from "node:fs";
import { spawn } from "node:child_process";

const PS = "C:\\Program Files\\PowerShell\\7\\pwsh.exe";
const PLUGIN = new URL("./index.js", import.meta.url);
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

/* ---------- Extract the EXACT verbatim production MINIMIZE_PS from index.js ---------- */
function productionMinimizePS() {
  const src = fs.readFileSync(PLUGIN, "utf8");
  const tok = "const MINIMIZE_PS = `";
  const s = src.indexOf(tok);
  if (s < 0) throw new Error("MINIMIZE_PS start token not found");
  const body = s + tok.length;
  const e = src.indexOf("`;", body);
  if (e < 0) throw new Error("MINIMIZE_PS end token not found");
  let ps = src.slice(body, e);
  const rep = (a, b) => { ps = ps.split(a).join(b); };
  rep("${JSON.stringify(PROFILE)}", JSON.stringify("User Data Agent"));
  rep("${POLL_MS}", "500");
  rep("${PID_REFRESH_POLLS}", "4");
  rep("${HOOK_EVENTS.join(', ')}", "0x3, 0x8002, 0x800b");
  if (ps.includes("${")) throw new Error("unresolved ${...} interpolation in MINIMIZE_PS");
  return ps;
}

/* ---------- Phase 1: one-shot minimize ---------- */
function minimizeScript(pid) {
  return `
$ErrorActionPreference='Stop'
$typeSrc = @'
using System;
using System.Runtime.InteropServices;
public class BBMWin {
  public delegate bool EnumProc(IntPtr h, IntPtr l);
  [DllImport("user32.dll")] public static extern bool EnumWindows(EnumProc cb, IntPtr l);
  [DllImport("user32.dll")] public static extern uint GetWindowThreadProcessId(IntPtr h, out uint pid);
  [DllImport("user32.dll")] public static extern bool ShowWindow(IntPtr h, int cmd);
  [DllImport("user32.dll")] public static extern bool IsIconic(IntPtr h);
  [DllImport("user32.dll")] public static extern bool IsWindowVisible(IntPtr h);
}
'@
if(-not("BBMWin" -as [type])) { Add-Type -TypeDefinition $typeSrc }
$targetPid = [uint32]${pid}
$script:minimized = 0
$script:iconic = $false
$cb = [BBMWin+EnumProc]{ param($h,$l)
  [uint32]$wpid = 0
  [void][BBMWin]::GetWindowThreadProcessId($h,[ref]$wpid)
  if($wpid -eq $targetPid -and [BBMWin]::IsWindowVisible($h)) {
    [void][BBMWin]::ShowWindow($h,6)
    if([BBMWin]::IsIconic($h)) { $script:minimized++; $script:iconic = $true }
  }
  return $true
}
[void][BBMWin]::EnumWindows($cb,[IntPtr]::Zero)
Write-Output ("SELFTEST_RESULT minimized={0} iconic={1}" -f $script:minimized,$script:iconic)
`;
}

/* ---------- Phase 2: persistent 100ms poll backstop loop ---------- */
function persistentLoopScript(pid) {
  return `
$ErrorActionPreference='Stop'
$typeSrc = @'
using System;
using System.Runtime.InteropServices;
public class BBMWin {
  public delegate bool EnumProc(IntPtr h, IntPtr l);
  [DllImport("user32.dll")] public static extern bool EnumWindows(EnumProc cb, IntPtr l);
  [DllImport("user32.dll")] public static extern uint GetWindowThreadProcessId(IntPtr h, out uint pid);
  [DllImport("user32.dll")] public static extern bool ShowWindow(IntPtr h, int cmd);
  [DllImport("user32.dll")] public static extern bool IsIconic(IntPtr h);
  [DllImport("user32.dll")] public static extern bool IsWindowVisible(IntPtr h);
}
'@
if(-not("BBMWin" -as [type])) { Add-Type -TypeDefinition $typeSrc }
$targetPid = [uint32]${pid}
$cb = [BBMWin+EnumProc]{ param($h,$l)
  [uint32]$wpid = 0
  [void][BBMWin]::GetWindowThreadProcessId($h,[ref]$wpid)
  if($wpid -eq $targetPid -and [BBMWin]::IsWindowVisible($h)) { [void][BBMWin]::ShowWindow($h,6) }
  return $true
}
$i = 0
while($i -lt 100) {
  try { [void][BBMWin]::EnumWindows($cb,[IntPtr]::Zero) } catch { Write-Output ("LOOP_ERR " + $_.Exception.Message) }
  if(($i % 5) -eq 0) { Write-Output ("BBM_TICK " + $i) }
  $i++
  Start-Sleep -Milliseconds 100
}
Write-Output "LOOP_DONE"
`;
}

// Find the target HWND, restore (SW_RESTORE + PostMessage SC_RESTORE fallback),
// report IsIconic at each stage. Used for the poll-backstop phase.
function restoreScript(pid) {
  return `
$ErrorActionPreference='Stop'
$typeSrc = @'
using System;
using System.Runtime.InteropServices;
public class BBMWin {
  public delegate bool EnumProc(IntPtr h, IntPtr l);
  [DllImport("user32.dll")] public static extern bool EnumWindows(EnumProc cb, IntPtr l);
  [DllImport("user32.dll")] public static extern uint GetWindowThreadProcessId(IntPtr h, out uint pid);
  [DllImport("user32.dll")] public static extern bool ShowWindow(IntPtr h, int cmd);
  [DllImport("user32.dll")] public static extern bool IsIconic(IntPtr h);
  [DllImport("user32.dll")] public static extern bool IsWindowVisible(IntPtr h);
  [DllImport("user32.dll")] public static extern bool PostMessage(IntPtr h, uint msg, IntPtr w, IntPtr l);
}
'@
if(-not("BBMWin" -as [type])) { Add-Type -TypeDefinition $typeSrc }
$targetPid = [uint32]${pid}
$script:hwnd = [IntPtr]::Zero
$cb = [BBMWin+EnumProc]{ param($h,$l)
  [uint32]$wpid = 0
  [void][BBMWin]::GetWindowThreadProcessId($h,[ref]$wpid)
  if($wpid -eq $targetPid -and [BBMWin]::IsWindowVisible($h)) { $script:hwnd = $h }
  return $true
}
[void][BBMWin]::EnumWindows($cb,[IntPtr]::Zero)
if($script:hwnd -eq [IntPtr]::Zero) { Write-Output "RESTORE_RESULT nohwnd=True"; exit 0 }
$before = [BBMWin]::IsIconic($script:hwnd)
$sawRestored = $false
for($k=0; $k -lt 50; $k++) {
  [void][BBMWin]::ShowWindow($script:hwnd,9)
  if(-not [BBMWin]::IsIconic($script:hwnd)) { $sawRestored = $true; break }
  [void][BBMWin]::PostMessage($script:hwnd,0x112,[IntPtr]0xF012,[IntPtr]::Zero)
}
$method = if($sawRestored) { "ShowWindow" } else { "PostMessage-fallback" }
Write-Output ("RESTORE_RESULT before={0} restored={1} method={2}" -f $before,$sawRestored,$method)
`;
}

// Check the current iconic state of the window without changing it.
function iconicScript(pid) {
  return `
$ErrorActionPreference='Stop'
$typeSrc = @'
using System;
using System.Runtime.InteropServices;
public class BBMWin {
  public delegate bool EnumProc(IntPtr h, IntPtr l);
  [DllImport("user32.dll")] public static extern bool EnumWindows(EnumProc cb, IntPtr l);
  [DllImport("user32.dll")] public static extern uint GetWindowThreadProcessId(IntPtr h, out uint pid);
  [DllImport("user32.dll")] public static extern bool IsIconic(IntPtr h);
  [DllImport("user32.dll")] public static extern bool IsWindowVisible(IntPtr h);
}
'@
if(-not("BBMWin" -as [type])) { Add-Type -TypeDefinition $typeSrc }
$targetPid = [uint32]${pid}
$script:iconic = $false
$cb = [BBMWin+EnumProc]{ param($h,$l)
  [uint32]$wpid = 0
  [void][BBMWin]::GetWindowThreadProcessId($h,[ref]$wpid)
  if($wpid -eq $targetPid -and [BBMWin]::IsWindowVisible($h)) { $script:iconic = [BBMWin]::IsIconic($h) }
  return $true
}
[void][BBMWin]::EnumWindows($cb,[IntPtr]::Zero)
Write-Output ("ICONIC_RESULT iconic={0}" -f $script:iconic)
`;
}

/* ---------- HOOK phase: 5 restore cycles, high-frequency IsIconic sampling ---------- */
function hookMeasureScript(pid) {
  return `
$ErrorActionPreference='Stop'
$typeSrc = @'
using System;
using System.Runtime.InteropServices;
using System.Diagnostics;
using System.Text;
public class BBMWin {
  public delegate bool EnumProc(IntPtr h, IntPtr l);
  [DllImport("user32.dll")] public static extern bool EnumWindows(EnumProc cb, IntPtr l);
  [DllImport("user32.dll")] public static extern uint GetWindowThreadProcessId(IntPtr h, out uint pid);
  [DllImport("user32.dll")] public static extern bool ShowWindow(IntPtr h, int cmd);
  [DllImport("user32.dll")] public static extern bool IsIconic(IntPtr h);
  [DllImport("user32.dll")] public static extern bool IsWindowVisible(IntPtr h);
  [DllImport("user32.dll")] public static extern bool PostMessage(IntPtr h, uint msg, IntPtr wParam, IntPtr lParam);
  // Tight managed poll: a PowerShell-level loop with Start-Sleep misses the
  // sub-millisecond non-iconic frame a synchronous hook leaves behind.
  public static string Measure(IntPtr h, int cycles, out string lats) {
    var sw = Stopwatch.StartNew();
    var sb = new StringBuilder();
    int restoredN = 0, reminN = 0;
    double worst = 0.0;
    long dl0 = sw.ElapsedMilliseconds + 3000;
    while (!IsIconic(h) && sw.ElapsedMilliseconds < dl0) { }
    int attempts = 0;
    while (restoredN < cycles && attempts < cycles * 4) {
      attempts++;
      // Settle iconic first so every measured cycle starts from the same state.
      long dlSettle = sw.ElapsedMilliseconds + 2000;
      while (!IsIconic(h) && sw.ElapsedMilliseconds < dlSettle) { }
      ShowWindow(h, 9);   // SW_RESTORE
      PostMessage(h, 0x0112, new IntPtr(0xF012), IntPtr.Zero); // SC_RESTORE fallback
      double tRestore = -1.0;
      long dl2 = sw.ElapsedMilliseconds + 2000;
      while (sw.ElapsedMilliseconds < dl2) {
        if (!IsIconic(h)) { tRestore = sw.Elapsed.TotalMilliseconds; break; }
      }
      if (tRestore < 0) continue; // hook minimized before any observable frame; retry
      restoredN++;
      long dl3 = sw.ElapsedMilliseconds + 2000;
      while (sw.ElapsedMilliseconds < dl3) {
        if (IsIconic(h)) {
          reminN++;
          double lat = sw.Elapsed.TotalMilliseconds - tRestore;
          if (sb.Length > 0) sb.Append(',');
          sb.Append(lat.ToString("F1"));
          if (lat > worst) worst = lat;
          break;
        }
      }
    }
    lats = sb.ToString();
    return string.Format("SELFTEST_HOOK restored={0}/5 reminimized={1}/5 worst_ms={2:F1}", restoredN, reminN, worst);
  }
}
'@
if(-not("BBMWin" -as [type])) { Add-Type -TypeDefinition $typeSrc }
$targetPid = [uint32]${pid}
$script:hwnd = [IntPtr]::Zero
$cb = [BBMWin+EnumProc]{ param($h,$l)
  [uint32]$wpid = 0
  [void][BBMWin]::GetWindowThreadProcessId($h,[ref]$wpid)
  if($wpid -eq $targetPid -and [BBMWin]::IsWindowVisible($h)) { $script:hwnd = $h }
  return $true
}
[void][BBMWin]::EnumWindows($cb,[IntPtr]::Zero)
if($script:hwnd -eq [IntPtr]::Zero){ Write-Output "SELFTEST_HOOK nohwnd=True"; exit 0 }
$latOut = ''
Write-Output ([BBMWin]::Measure($script:hwnd,5,[ref]$latOut))
Write-Output ("SELFTEST_HOOK_LATS " + $latOut)
`;
}

function runPs(script, env) {
  return new Promise((resolve, reject) => {
    let out = "", err = "";
    const child = spawn(PS, ["-NoProfile", "-NonInteractive", "-Command", script],
      { windowsHide: true, stdio: ["ignore", "pipe", "pipe"], env: env || process.env });
    child.stdout.on("data", (d) => { out += d.toString(); });
    child.stderr.on("data", (d) => { err += d.toString(); });
    child.on("error", reject);
    child.on("close", (code) => resolve({ code, out: out.trim(), err: err.trim() }));
  });
}

function startPs(script, env) {
  // Piped stdio (NOT detached) keeps this pwsh alive and lets us watch ticks;
  // it is killed in finally. charmap itself must be detached or its window dies.
  let out = "", err = "";
  const child = spawn(PS, ["-NoProfile", "-NonInteractive", "-Command", script],
    { windowsHide: true, stdio: ["ignore", "pipe", "pipe"], env: env || process.env });
  child.stdout.on("data", (d) => { out += d.toString(); });
  child.stderr.on("data", (d) => { err += d.toString(); });
  child.on("error", () => {});
  return { child, getOut: () => out, getErr: () => err };
}

let win = null;
let loop = null;
let hookLoop = null;
try {
  // charmap.exe owns a visible top-level window from the moment it is spawned.
  // It must be FULLY detached (stdio "ignore" + unref): with a piped stdio the
  // window dies within ~1s when the parent shell's pipe closes in this session.
  win = spawn("charmap.exe", [], { detached: true, stdio: "ignore" });
  win.unref();
  win.on("error", () => {});
  let first = null;
  for (let i = 0; i < 20; i++) {
    await sleep(300);
    first = await runPs(minimizeScript(win.pid));
    if (/SELFTEST_RESULT minimized=[1-9]/.test(first.out)) break;
  }

  if (win.exitCode !== null || win.pid === undefined) {
    throw new Error("charmap.exe failed to stay running (exitCode=" + win.exitCode + ")");
  }

  // Phase 1: one-shot minimize (first result from the wait loop above).
  const res = first;
  if (res.err) console.error("PS_STDERR", res.err);
  if (res.code !== 0) throw new Error("pwsh exited " + res.code);

  const m = /SELFTEST_RESULT minimized=(\d+) iconic=(True|False)/i.exec(res.out);
  const minimized = m ? Number(m[1]) : 0;
  const iconic = m ? m[2].toLowerCase() === "true" : false;
  console.log(`SELFTEST minimized=${minimized} iconic=${iconic}`);

  // Phase 2: persistent tight loop, then restore, then verify re-minimize.
  loop = startPs(persistentLoopScript(win.pid));
  await sleep(500);

  const r = await runPs(restoreScript(win.pid));
  if (r.err) console.error("RESTORE_STDERR", r.err);
  const rm = /RESTORE_RESULT before=(True|False) restored=(True|False) method=(\w+)/i.exec(r.out);
  const restored = rm ? rm[2].toLowerCase() === "true" : false;
  const method = rm ? rm[3] : "none";

  await sleep(500);

  const i = await runPs(iconicScript(win.pid));
  const im = /ICONIC_RESULT iconic=(True|False)/i.exec(i.out);
  const reminimized = im ? im[1].toLowerCase() === "true" : false;

  console.log(`SELFTEST_REMIN restored=${restored} reminimized=${reminimized}`);
  console.log(`SELFTEST_REMIN_DETAIL method=${method} loop_ticks=${(loop.getOut().match(/BBM_TICK/g) || []).length} restore_raw=${r.out} iconic_raw=${i.out}`);

  // Phase 3: FULL v3 production MINIMIZE_PS with the WinEvent hook. Inject the
  // charmap PID via BBM_TARGET_PID (the script's override), wait for BBM_HOOKS
  // and a BBM_TICK confirming the hook installed and the loop is alive, then
  // drive 5 restore cycles and measure restore->re-minimized latency.
  if (loop && loop.child && loop.child.pid) {
    try { process.kill(loop.child.pid); } catch {}
    loop = null;
  }
  await sleep(200);

  const prodPS = productionMinimizePS();
  hookLoop = startPs(prodPS, { ...process.env, BBM_TARGET_PID: String(win.pid) });
  // Wait for hook-install confirmation and at least one backstop tick (~500ms).
  let hookReady = false, hookInfo = "", hookErrs = "";
  for (let k = 0; k < 40; k++) {
    await sleep(150);
    const o = hookLoop.getOut();
    if (/BBM_HOOKS n=/.test(o) && /BBM_TICK/.test(o)) { hookReady = true; break; }
  }
  const hookOut = hookLoop.getOut();
  const hm = /BBM_HOOKS n=(\d+) pids=(\d+)/.exec(hookOut);
  hookInfo = hm ? `hooks=${hm[1]} pids=${hm[2]}` : "hooks=? pids=?";
  const hookErrLines = hookOut.split(/\r?\n/).filter((l) => l.includes("BBM_HOOK_ERROR") || l.includes("BBM_ERROR"));
  hookErrs = hookErrLines.join(" | ");
  if (hookLoop.getErr().trim()) hookErrs += " STDERR=" + hookLoop.getErr().trim();
  console.log(`SELFTEST_HOOKSETUP ready=${hookReady} ${hookInfo} ticks=${(hookOut.match(/BBM_TICK/g) || []).length}${hookErrs ? " errors=" + hookErrs : ""}`);

  const hmres = await runPs(hookMeasureScript(win.pid));
  if (hmres.err) console.error("HOOK_STDERR", hmres.err);
  const hk = /SELFTEST_HOOK restored=(\d+)\/5 reminimized=(\d+)\/5 worst_ms=([\d.]+)/.exec(hmres.out);
  const hookRestored = hk ? Number(hk[1]) : 0;
  const hookRemin = hk ? Number(hk[2]) : 0;
  const hookWorst = hk ? Number(hk[3]) : Infinity;
  const latLine = /SELFTEST_HOOK_LATS ([^\r\n]*)/.exec(hmres.out);
  console.log(`SELFTEST_HOOK restored=${hookRestored}/5 reminimized=${hookRemin}/5 worst_ms=${hk ? hk[3] : "n/a"}`);
  console.log(`SELFTEST_HOOK_DETAIL lats=${latLine ? latLine[1] : "n/a"} raw=${hmres.out}`);

  process.exitCode = (iconic && restored && reminimized && hookReady && hookRestored === 5 && hookRemin === 5 && hookWorst < 50) ? 0 : 1;
} catch (e) {
  console.error("SELFTEST_ERROR " + (e && e.message ? e.message : String(e)));
  process.exitCode = 1;
} finally {
  if (hookLoop && hookLoop.child && hookLoop.child.pid) {
    try { process.kill(hookLoop.child.pid); } catch {}
  }
  if (loop && loop.child && loop.child.pid) {
    try { process.kill(loop.child.pid); } catch {}
  }
  if (win && win.pid) {
    try { process.kill(win.pid); } catch {}
  }
}
