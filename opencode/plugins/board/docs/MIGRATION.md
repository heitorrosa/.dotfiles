# Migration

Moving the board from the live install to the refactored fork, and back. The
path is **live → fork → verify → merge back to live**. Never edit the live tree
while a swarm is running.

| Role | Path |
| --- | --- |
| Live install | `C:\Users\Administrator\.config\opencode\plugins\board` |
| Refactor fork | `C:\Users\Administrator\.local\share\opencode\swarm-refactor\board-split` |
| Board state | `C:\Users\Administrator\.local\share\opencode\board` |

The state directory is **shared** by both copies. It is not part of the plugin
tree and must not be copied into a worktree or committed.

## 0. Freeze the live tree

```powershell
# Confirm no swarm is mid-flight: list active tasks
# (from a router session) board_task_list({ status: "running" })
# and board_digest. Do not proceed while tasks are running.
```

Do not copy, edit, or delete anything under `plugins\board` while workers are
attached. A live edit can be picked up by a reload mid-task and change hook
behavior under a running worker.

## 1. Back up the live tree and untracked files

`~/.config/opencode` is a git repo and is frequently dirty. Capture both the
tracked diff and everything untracked before touching anything:

```powershell
$live = "C:\Users\Administrator\.config\opencode\plugins\board"
$bak  = "C:\Users\Administrator\AppData\Local\Temp\opencode\board-backup-$(Get-Date -Format yyyyMMdd-HHmmss)"
New-Item -ItemType Directory -Force -Path $bak | Out-Null
Copy-Item -Recurse -Force $live (Join-Path $bak "board")
# Record the tracked/untracked state of the parent repo
git -C C:\Users\Administrator\.config\opencode status --porcelain | Set-Content (Join-Path $bak "status.txt")
```

Keep `config.json` from the **live** copy. It may carry local overrides (for
example `pending_nudge_ms`) that the fork should not silently replace. If the
fork's `config.json` differs, diff them and decide explicitly:

```powershell
Compare-Object `
  (Get-Content "$live\config.json") `
  (Get-Content "C:\Users\Administrator\.local\share\opencode\swarm-refactor\board-split\config.json")
```

## 2. Build the fork

```powershell
cd C:\Users\Administrator\.local\share\opencode\swarm-refactor\board-split
node --test test/*.test.js
```

Require a green suite (currently `pass 113 / fail 0`, or the updated baseline)
before merging. Do not copy a red fork over live.

## 3. Parity checks (hash + tree)

Before and after the copy, compare the file set and hashes so nothing is missed
and nothing stale is left behind:

```powershell
$live = "C:\Users\Administrator\.config\opencode\plugins\board"
$fork = "C:\Users\Administrator\.local\share\opencode\swarm-refactor\board-split"

# File inventory (relative paths)
$liveFiles = Get-ChildItem $live -Recurse -File |
  ForEach-Object { $_.FullName.Substring($live.Length + 1) } | Sort-Object
$forkFiles = Get-ChildItem $fork -Recurse -File |
  ForEach-Object { $_.FullName.Substring($fork.Length + 1) } | Sort-Object
Compare-Object $liveFiles $forkFiles

# Hash parity per file
Get-ChildItem $fork -Recurse -File | ForEach-Object {
  $rel = $_.FullName.Substring($fork.Length + 1)
  $l = Join-Path $live $rel
  [pscustomobject]@{
    Path   = $rel
    Same   = (Test-Path $l) -and
             ((Get-FileHash $_.FullName).Hash -eq (Get-FileHash $l).Hash)
  }
} | Where-Object { -not $_.Same } | Format-Table -Auto
```

Expect differences only for the files you intend to change (the refactor's
source split and docs). Anything else is a signal to stop.

## 4. Merge fork → live

Copy the fork over the live tree **including** the intended deletions, but
preserve the live `config.json` decided in step 1. A mirror copy is simplest:

```powershell
$live = "C:\Users\Administrator\.config\opencode\plugins\board"
$fork = "C:\Users\Administrator\.local\share\opencode\swarm-refactor\board-split"

# Save local config, mirror the fork, restore local config
Copy-Item "$live\config.json" "$env:TEMP\board-config.local.json" -Force
robocopy $fork $live /MIR /XD node_modules .git /NFL /NDL /NJH /NJS | Out-Null
Copy-Item "$env:TEMP\board-config.local.json" "$live\config.json" -Force
```

`/MIR` deletes files in `live` that are absent from `fork`. That is what you
want for a clean refactor, but confirm step 3 showed no unexpected files first.
If you only want additive changes, use `/E` without `/MIR`.

## 5. Verify installed

```powershell
cd C:\Users\Administrator\.config\opencode\plugins\board
node --test test/*.test.js
node --check src/index.js
Get-Content package.json
```

Then restart OpenCode so the plugin reloads. On startup the disposer awaits the
previous instance, so a hot reload is safe, but a full restart is the
deterministic check.

## 6. Smoke test in a fresh session

1. `board_digest` returns a root without error.
2. `board_read({ limit: 1 })` returns the tail of the board.
3. Create a throwaway task, dispatch, attach, post, verdict — then cancel and
   remove the worktree. This proves the six hooks are wired in the new build.

## Rollback

If anything fails after merge, restore the backup:

```powershell
$bak = "<the backup dir from step 1>\board"
$live = "C:\Users\Administrator\.config\opencode\plugins\board"
robocopy $bak $live /MIR /NFL /NDL /NJH /NJS | Out-Null
```

Then restart OpenCode. Because state lives outside the plugin, a rollback never
touches board/task data; only the code reverts.

## Rules

- **No live edits during a swarm.** Freeze first, or work entirely in the fork
  and copy later.
- **Never copy the state dir** into a worktree; `board` is a runtime directory.
- **Keep local `config.json`.** Do not overwrite live overrides with the fork's
  shipped file.
- **Hashes before and after.** A green test run does not prove the file tree
  matches what you intended to ship.
- **One direction at a time.** Merge fork → live, verify, then delete stale fork
  artifacts only after live is green.
