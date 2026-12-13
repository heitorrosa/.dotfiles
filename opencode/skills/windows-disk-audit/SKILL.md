---
name: windows-disk-audit
description: Deep read-only Windows C: disk audit and reclaim report
tags: windows, disk, cleanup, audit
---
# Windows Disk Space Audit

## When to Use
- A Windows machine lost free space unexpectedly, or needs a periodic cleanup audit.
- The user asks "what is eating my disk" or "what can I delete".
- Always read-only first: measure, classify, report. Delete only with explicit user confirmation.

## Procedure (wave 1: inventory)
1. Ground truth: used = Size - FreeSpace on the target volume.
2. Slice the disk by root so lanes are disjoint: C:\Windows + system files; C:\Users; C:\ProgramData; C:\Program Files(+x86); root-level custom dirs. With a swarm, one lane per slice plus one audit seat that re-measures the top findings.
3. Per root: recursive per-child sums, skip reparse points, -ErrorAction SilentlyContinue, rank descending, drill two levels into anything > 1 GB.
4. Measure the special artifacts: pagefile/hiberfil/swapfile, VSS, WinSxS, DriverStore, Windows Installer, Delivery Optimization, WER, Temp, crash dumps, Docker/WSL vhdx.
5. Growth forensics: files with LastWriteTime in the last 14 days (7-day subtotal), aggregated by path group; compare against the reported free-space delta.
6. Classify every significant item SAFE / REVIEW / KEEP with exact path, bytes, what breaks if removed, recommended action.
7. Audit: independently re-measure the top 20, check parent/child overlaps, reconcile lane totals against used space.
8. Persist the report. Never delete during the audit.

## Procedure (wave 2: deeper analysis)
9. Allocation truth (the reconciliation equation): Used = walk-unique + VSS + reserved storage + NTFS metadata + denied dirs + residual. Sources: fsutil volume diskfree / fsinfo ntfsinfo (total/free/reserved clusters, $MFT), fsutil filelayout for metadata ids, vssadmin list shadowstorage, DISM /Online /Get-ReservedStorageState, robocopy <dir> NULL /L /B /S for ACL-denied dirs (backup semantics), GetCompressedFileSizeW for true allocation, hardlink dedupe by NTFS file id (fsutil hardlink list). A healthy audit closes with residual < 0.5% of used (directory $I30 indexes, ADS, delete-pending, live drift).
10. Duplicate content: group ALL files >= 10 MB by exact Length; first-64KB SHA256 per group; full SHA256 only for head collisions; report reclaimable per group with every copy path. Check hardlinks (fsutil hardlink list) before calling copies reclaimable, and remember shared HF blobs free less than the nominal sum.
11. Timeline: bucket files by CreationTime and LastWriteTime per ISO week; cross-check against the free-space curve (free_now + created_since(t) = upper bound of free at t). This distinguishes staged provisioning waves from one recent loss.
12. Per-app last-used evidence: Steam userdata\<id>\config\localconfig.vdf LastPlayed, appmanifest LastUpdated, newest file write elsewhere. Rank games/apps by size with last-used, so "keep or uninstall" is a user decision with data behind it.

## Commands (pwsh)
- Free space: Get-CimInstance Win32_LogicalDisk -Filter "DeviceID='C:'" | Select-Object Size,FreeSpace
- Per-child sums: $root='<path>'; foreach ($d in Get-ChildItem -LiteralPath $root -Directory -Force -ErrorAction SilentlyContinue) { if ($d.Attributes -band [IO.FileAttributes]::ReparsePoint) { continue }; $sum=(Get-ChildItem -LiteralPath $d.FullName -Recurse -Force -File -ErrorAction SilentlyContinue | Measure-Object -Sum Length).Sum; '{0,15:N0}  {1}' -f $sum, $d.FullName }
- Hidden system files: Get-Item C:\pagefile.sys,C:\hiberfil.sys,C:\swapfile.sys -Force | Select-Object Name,Length
- Hibernation: powercfg /a
- Shadow copies: vssadmin list shadowstorage ; vssadmin list shadows
- Component store: DISM /Online /Cleanup-Image /AnalyzeComponentStore (reclaim only via /StartComponentCleanup)
- Drivers: pnputil /enum-drivers
- Recent growth: Get-ChildItem <root> -Recurse -Force -File -ErrorAction SilentlyContinue | Where-Object LastWriteTime -gt (Get-Date).AddDays(-14) | Measure-Object -Sum Length
- Allocation: fsutil volume diskfree C: ; fsutil fsinfo ntfsinfo C: ; fsutil file layout "<file>" (metadata ids) ; fsutil hardlink list "<file>"
- Denied dirs: robocopy "<dir>" NULL /L /B /S /NJH /NJS /NP /R:0 /W:0 (lists sizes without writing)

## Reclaim Playbook (safest first)
1. SAFE caches: Temp files older than 7 days, Delivery Optimization, unused HuggingFace models, npm/pip/nuget/vcpkg/gradle caches, browser Cache dirs, WER reports, Prefetch, CBS logs.
2. Duplicate copies (hash-confirmed): keep one copy per group, delete the rest only after checking hardlinks and who uses each path (active worktrees, caches).
3. WinSxS backups: DISM /Online /Cleanup-Image /StartComponentCleanup. Never delete WinSxS by hand.
4. VSS: keep the newest restore point, delete the oldest shadows.
5. hiberfil: powercfg /h off only if hibernation is unused.
6. Docker/WSL vhdx: prune inside Docker first (builder prune, image prune -a, volume rm for 0-link volumes), then compact the vhdx; never delete the file.
7. Orphaned MSIs: map against registry LocalPackage refs, back up, then remove.
8. Games and app data: user decision, uninstall via the official client; use last-played evidence.
9. Pagefile: resize or move only via System settings.

## Pitfalls
- Units: "GB" from PowerShell is GiB (1 GiB = 1.074 GB decimal). Never compare a decimal-GB reading with a GiB reading; that mistake looks like a 26 GB loss when it is 5. Wave-2 reports may label GiB as GB.
- Hardlinks: WinSxS shares GBs with System32; never add them (DISM reports the true size). Duplicate groups can also be hardlinks - check before calling them reclaimable.
- Sparse vhdx: file Length overstates WSL disks; check Valid Data Length or fsutil sparse queryflag.
- Junctions (C:\Users\All Users, WinSxS links): skip ReparsePoint or you double count and can loop.
- Harness read_shell limits: switches are passed as literal argv so "Get-ChildItem <path> -Force" silently returns nothing; '$' in arguments is rejected; no pipes. Recursive sums and aggregation need a shell-enabled task.
- Paths with parentheses ("C:\Program Files (x86)") must be quoted.
- Never hand-delete: registry-referenced MSIs, active DriverStore packages, WinSxS, pagefile/hiberfil while in use, WindowsApps.
- Defender and some ProgramData paths are access-denied: count them as unmeasured, not zero; probe them with robocopy /L /B.
- Updates replace files: recent-writes bytes are gross, not net growth.
- HF hub blobs are shared across model repos: per-repo sizes overlap, deleting one repo frees only its unique blobs.
- Snapshots go stale: a report is a point in time; re-measure before acting on it (free space drifted GBs during one audit).
- GetCompressedFileSizeW returns unrounded lengths for normal files; add 4 KiB cluster rounding yourself or the allocation sum undershoots.

## Verification
- Re-measure the top 20 independently; expect <1% drift on live paths.
- Lane totals should reach ~99% of used space; any overshoot after adding VSS should equal known hardlink sharing.
- Reconciliation: walk-unique + VSS + reserved + metadata + denied + residual = used, residual < 0.5%.
- Mystery files: identify the producer (signature, handles, registry) before ever recommending deletion.

## Baseline HEITOR-W11 (2026-12-09)
- 931.3 GiB volume, ~291 GiB free (312.6 GB), ~640 GiB used, Windows 11 build 26300.
- Largest: Steam 171.87 GB, HoYoPlay/Genshin 156.86 GB (145.63 GiB game dir), Docker vhdx 37.53 GB, pagefile 36.51 GB, VALORANT 36.45 GB, WinSxS 18.82 GB apparent (18.01 actual, 10.05 backups), Temp 16.33 GB, hiberfil 13.57 GB, VSS 11.7-14.2 GB, opencode state 10.71 GB, musa 10.62 GB, pmais-scrapers 9.18 GB, HuggingFace 7.38 GB, Python312 6.67 GB, CordialWSL 6.47 GB.
- 14-day writes 173.10 GiB: Docker 34.95, VALORANT update 32.45, ML blobs ~35, Temp 14.5, HF 6.28, opencode worktrees 8.29, WSL 4.29.
- Timeline: space went in waves, not one loss - w/c 11-09 +349.79 GiB created (games, Docker/WSL), w/c 11-16 +87.43, w/c 11-30 +61.83 (ML blobs, WSL), w/c 12-07 +40.69 (Windows Update, Docker).
- Duplicates: 33.03 GB nominal reclaimable in 291 SHA256-confirmed groups (model blobs 18.54 GB; hardlinks may reduce it).
- Unidentified: C:\Windows\392667600.dat 268,440,632 B, self-describing proprietary cache, do not delete.
