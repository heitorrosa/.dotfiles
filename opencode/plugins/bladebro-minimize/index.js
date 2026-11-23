// bladebro-minimize plugin v3 - keeps the bladebro (Thorium) window minimized.
// A WinEvent hook (WINEVENT_OUTOFCONTEXT) minimizes synchronously the instant
// Windows shows/restores/foregrounds the target window, before it can paint.
// A slow 500ms poll is kept ONLY as a backstop (and to refresh the CIM PID set).
// ONE long-lived pwsh owns the hook, the message pump and the backstop.

import { spawn } from "node:child_process";

let PluginApi = null;
try {
  const m = await import("@opencode/plugin");
  PluginApi = (m && (m.Plugin || m.default)) || null;
} catch {
  // Tests and source checks import this module without the host package.
}
const define = (spec) => (PluginApi && typeof PluginApi.define === "function") ? PluginApi.define(spec) : spec;

const ID = "bladebro-minimize";
const PS = "C:\\Program Files\\PowerShell\\7\\pwsh.exe";
const PROFILE = "User Data Agent";
const GLOBAL_KEY = Symbol.for("bladebro-minimize/controller");
const POLL_MS = 500;          // backstop cadence (was 100 in v2)
const PID_REFRESH_POLLS = 4;   // refresh CIM every 4 backstop ticks (~2s)
const HOOK_EVENTS = [0x0003, 0x8002, 0x800B]; // FOREGROUND, OBJECT_SHOW, OBJECT_LOCATIONCHANGE

// ONE persistent pwsh. The profile string and numeric constants are injected
// from JS values so they can never drift. The C# source is a single-quoted
// here-string; the closing '@ MUST sit at column 0 of its own line.
const MINIMIZE_PS = `
$ErrorActionPreference='Stop'
$typeSrc = @'
using System;
using System.Runtime.InteropServices;
public class BBMHook {
  public delegate void WinEventProc(IntPtr hWinEventHook, uint eventType, IntPtr hwnd, int idObject, int idChild, uint dwEventThread, uint dwmsEventTime);
  public delegate bool EnumProc(IntPtr h, IntPtr l);
  [DllImport("user32.dll", SetLastError=true)] public static extern IntPtr SetWinEventHook(uint eventMin, uint eventMax, IntPtr hmod, WinEventProc cb, uint idProcess, uint idThread, uint dwflags);
  [DllImport("user32.dll")] public static extern bool UnhookWinEvent(IntPtr h);
  [DllImport("user32.dll")] public static extern void GetWindowThreadProcessId(IntPtr h, out uint pid);
  [DllImport("user32.dll")] public static extern bool ShowWindow(IntPtr h, int cmd);
  [DllImport("user32.dll")] public static extern bool IsIconic(IntPtr h);
  [DllImport("user32.dll")] public static extern bool IsWindowVisible(IntPtr h);
  [DllImport("user32.dll")] public static extern bool EnumWindows(EnumProc cb, IntPtr l);
  [DllImport("user32.dll")] public static extern int GetMessage(out MSG lpMsg, IntPtr hWnd, uint fMin, uint fMax);
  [DllImport("user32.dll")] public static extern bool PeekMessage(out MSG lpMsg, IntPtr hWnd, uint fMin, uint fMax, uint wRemoveMsg);
  [DllImport("user32.dll")] public static extern bool TranslateMessage(ref MSG m);
  [DllImport("user32.dll")] public static extern IntPtr DispatchMessage(ref MSG m);
  [DllImport("user32.dll")] public static extern uint MsgWaitForMultipleObjects(uint n, IntPtr handles, bool waitAll, uint ms, uint wakeMask);
  [StructLayout(LayoutKind.Sequential)] public struct POINT { public int X; public int Y; }
  [StructLayout(LayoutKind.Sequential)] public struct MSG { public IntPtr hwnd; public uint message; public IntPtr wParam; public IntPtr lParam; public uint time; public POINT pt; }
}
'@
if(-not("BBMHook" -as [type])) { Add-Type -TypeDefinition $typeSrc }
$profile = ${JSON.stringify(PROFILE)}

function Get-Targets {
  $set = [System.Collections.Generic.HashSet[uint32]]::new()
  if($env:BBM_TARGET_PID) { [void]$set.Add([uint32]$env:BBM_TARGET_PID); return ,$set }
  $pids = Get-CimInstance Win32_Process -Filter "Name='thorium.exe'" | Where-Object { $_.CommandLine -like "*$profile*" } | Select-Object -ExpandProperty ProcessId
  foreach($p in $pids) { if($null -ne $p) { [void]$set.Add([uint32]$p) } }
  return ,$set
}

$script:target = Get-Targets
$script:hookMin = 0
$script:hooks = @()

# Synchronous minimize: fires on the hook-installing thread as the OS shows,
# restores or foregrounds a target top-level window, before it can paint.
$script:onEvent = [BBMHook+WinEventProc]{ param($hook,$evt,$hwnd,$idObj,$idChild,$thread,$time)
  if($hwnd -eq [IntPtr]::Zero -or $idObj -ne 0) { return }
  [uint32]$wpid = 0
  [BBMHook]::GetWindowThreadProcessId($hwnd,[ref]$wpid)
  if($script:target.Contains($wpid) -and [BBMHook]::IsWindowVisible($hwnd) -and -not [BBMHook]::IsIconic($hwnd)) {
    [void][BBMHook]::ShowWindow($hwnd,6)
    $script:hookMin++
  }
}

foreach($evt in @(${HOOK_EVENTS.join(', ')})) {
  $h = [BBMHook]::SetWinEventHook([uint32]$evt,[uint32]$evt,[IntPtr]::Zero,$script:onEvent,0,0,0)
  if($h -eq [IntPtr]::Zero) {
    Write-Output ("BBM_HOOK_ERROR event={0} lasterr={1}" -f $evt,[System.Runtime.InteropServices.Marshal]::GetLastWin32Error())
  } else {
    $script:hooks += $h
  }
}
Write-Output ("BBM_HOOKS n={0} pids={1}" -f $script:hooks.Count,$script:target.Count)

# Backstop callback: minimize any visible, non-iconic top-level target window.
$script:backCb = [BBMHook+EnumProc]{ param($h,$l)
  [uint32]$wpid = 0
  [BBMHook]::GetWindowThreadProcessId($h,[ref]$wpid)
  if($script:target.Contains($wpid) -and [BBMHook]::IsWindowVisible($h) -and -not [BBMHook]::IsIconic($h)) {
    [void][BBMHook]::ShowWindow($h,6)
  }
  return $true
}

$i = 0
$m = [BBMHook+MSG]::new()
$tickSw = [System.Diagnostics.Stopwatch]::StartNew()
try {
  while($true) {
    try {
      $w = [BBMHook]::MsgWaitForMultipleObjects(0,[IntPtr]::Zero,$false,${POLL_MS},0x04FF)  # QS_ALLINPUT
      if($w -eq 0x00000102) {  # WAIT_TIMEOUT -> run the backstop pass
        [void][BBMHook]::EnumWindows($script:backCb,[IntPtr]::Zero)
      } else {  # a message (including an out-of-context WinEvent) is queued -> pump it
        # Non-blocking drain: a QS_ wake need not have a retrievable GetMessage
        # message, so a blocking GetMessage here can freeze the whole loop.
        while([BBMHook]::PeekMessage([ref]$m,[IntPtr]::Zero,0,0,0x0001) -gt 0) {  # PM_REMOVE
          [void][BBMHook]::TranslateMessage([ref]$m)
          [void][BBMHook]::DispatchMessage([ref]$m)
          $m = [BBMHook+MSG]::new()
        }
      }
    } catch {
      Write-Output ("BBM_ERROR " + $_.Exception.Message)
    }
    # Wall-clock backstop tick: a steady WinEvent flood can keep the wait out of
    # the timeout branch, so cadence/refresh must not depend on that branch.
    if($tickSw.ElapsedMilliseconds -ge ${POLL_MS}) {
      $tickSw.Restart()
      $i++
      if(($i % ${PID_REFRESH_POLLS}) -eq 0) { $script:target = Get-Targets }
      Write-Output ("BBM_TICK pids={0} hookmin={1}" -f $script:target.Count,$script:hookMin)
    }
  }
} finally {
  foreach($h in $script:hooks) { [void][BBMHook]::UnhookWinEvent($h) }
}
`;

function getController() {
  let c = globalThis[GLOBAL_KEY];
  if (c) return c;
  c = { child: null, refs: 0, stopped: false };
  globalThis[GLOBAL_KEY] = c;
  return c;
}

function spawnChild(c) {
  let buf = "";
  const child = spawn(PS, ["-NoProfile", "-NonInteractive", "-Command", MINIMIZE_PS],
    { windowsHide: true, stdio: ["ignore", "pipe", "pipe"] });
  c.child = child;
  child.stdout.on("data", (d) => {
    buf += d.toString();
    let idx;
    while ((idx = buf.indexOf("\n")) >= 0) {
      const line = buf.slice(0, idx).trim();
      buf = buf.slice(idx + 1);
      if (line.startsWith("BBM_")) console.log("[bladebro-minimize]", line);
    }
  });
  const onExit = () => {
    if (c.child === child) c.child = null;
    if (!c.stopped) {
      const t = setTimeout(() => {
        if (!c.stopped && !c.child) spawnChild(c);
      }, 500);
      if (t.unref) t.unref();
    }
  };
  child.on("error", onExit);
  child.on("close", onExit);
}

function acquire() {
  const c = getController();
  c.refs += 1;
  if (!c.child) {
    c.stopped = false;
    spawnChild(c);
  }
  return c;
}

function release() {
  const c = globalThis[GLOBAL_KEY];
  if (!c) return;
  c.refs -= 1;
  if (c.refs <= 0) {
    c.stopped = true;
    if (c.child) c.child.kill();
    c.child = null;
    delete globalThis[GLOBAL_KEY];
  }
}

export default define({
  id: ID,
  async setup() {
    acquire();
    return () => { release(); };
  },
});
