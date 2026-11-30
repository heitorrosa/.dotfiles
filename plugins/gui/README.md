# gui (experimental)

A read-only probe plugin that adds a **Board** panel to the session side region
of OpenCode Desktop, plus the cache TUI (`./dist/tui.js`) and the board TUI
(`./dist/board-tui.js`). It proves plugin-driven GUI modification works: the panel
shows the current session and its direct child sessions.

Status: experimental. Not published.

## What it does

One package provides the GUI panel, the cache TUI and the board TUI:
`./gui-experimental`, and `./tui` (a composite wrapper over `./dist/tui.js` and
`./dist/board-tui.js`), so there is no separate board-tui config entry.

- Contributes one `Panel` (`id: "board"`, `region: "side"`, `width: "narrow"`)
  through the `./gui-experimental` export.
- Reads the current session id from the panel props and loads its direct
  children with `ctx.client.session.list({ parentID })`.
- Shows the current session and each child's agent, title and id.
- Has a Refresh button and an error line when the session list fails.

It writes nothing, adds no server route, and has no top-level page.

## Install (local directory)

The desktop app loads the GUI entry from its own background server, so the
plugin must be configured in the global `opencode.json(c)`:

```jsonc
{
  "plugins": ["C:/Users/Administrator/Documents/Repositories/opencode-nesting-int/gui"]
}
```

One `gui` entry now supplies both the GUI panel and the cache + board TUI; do
not add a separate `board-tui` entry.

`package.json` has a `name` and an `exports` map, so the `./gui-experimental`
entry resolves through them to `dist/gui-experimental.cjs`, and `./tui` resolves
to the composite `tui.js` wrapper.

## Build

```sh
npm install
npm run build
```

`npm run build` runs the Vite preset from `@opencode/plugin/gui/vite`
(`entry: src/gui.tsx`, `outFile: dist/gui-experimental.cjs`) and produces one
CommonJS bundle. The bundle is committed, so a checkout works without a build.

Check the artifact:

```sh
node --check dist/gui-experimental.cjs
```

During development, `npm run build -- --watch` rebuilds and reloads the panel
in every Desktop window on each change. The server entry does not restart.

## Known limits

- **Experimental.** Depends on the desktop app's `./gui-experimental` loading
  path; browser-tab loading is unverified.
- **Read-only.** No task-state writes, no `board_*` mutations, no resume,
  cancel or verdict controls.
- **Session tree only.** The panel lists the current session and its direct
  children. It does not walk deeper, show messages, or read board tasks yet.
  Task status is not wired.
- **Desktop only.** The panel lives in the session side region; there is no
  standalone page or route.
