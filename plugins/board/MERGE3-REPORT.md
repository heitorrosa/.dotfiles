# MERGE3 REPORT — autoAttach fix sync

Date: 2026-11-30
Source: C:\Users\Administrator\.local\share\opencode\swarm-refactor\board-split
Target: C:\Users\Administrator\.config\opencode\plugins\board

## Backup (baseline)
- Path: C:\Users\Administrator\.local\share\opencode\board.bak-20261130-185237
- Files: 63 (node_modules excluded)

## Changed files vs backup
- CHANGED src\hooks.js
- CHANGED src\host\binding.js
- CHANGED test\hooks.test.js
- CHANGED test\tools.test.js

(No files added or removed.)

## config.json SHA256
- Before: 907BA3902D27B1661C5DAAA1C09F01D5D6179EEE23DA8A446CF34B55C6250ECD
- After:  907BA3902D27B1661C5DAAA1C09F01D5D6179EEE23DA8A446CF34B55C6250ECD
- Match: YES

## Suite (node --test test/*.test.js)
- tests 117 / pass 117 / fail 0 / cancelled 0 / skipped 0

## node --check (all live src *.js)
- Result: OK (no failures)

## Rollback
```powershell
$live="C:\Users\Administrator\.config\opencode\plugins\board"
$bak="C:\Users\Administrator\.local\share\opencode\board.bak-20261130-185237"
Remove-Item -Recurse -Force "$live\src","$live\test","$live\docs"
robocopy "$bak\src" "$live\src" /E | Out-Null
robocopy "$bak\test" "$live\test" /E | Out-Null
robocopy "$bak\docs" "$live\docs" /E | Out-Null
Copy-Item "$bak\README.md" "$live\README.md" -Force
```
Note: config.json was untouched (hash unchanged) and needs no restore.
