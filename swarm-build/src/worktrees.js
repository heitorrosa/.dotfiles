// Thin wrapper over the host's ctx.worktree surface so it can be faked in
// tests. ESM, Node built-ins only.
//
// The runtime validates the generated client endpoints, so these shapes win
// over @opencode/plugin's d.ts:
//   create({ projectID, from?, branch?, directory?, name? }) -> { directory }
//   remove({ projectID, directory, force }) -> void
//   list({ projectID }) -> { directory, type }[]

function directoryOf(result) {
  if (!result) return null;
  if (typeof result === "string") return result;
  if (typeof result.directory === "string") return result.directory;
  if (result.data && typeof result.data.directory === "string") {
    return result.data.directory;
  }
  return null;
}

export function createWorktrees(ctx, config = {}) {
  const projectID = config.project_id || (ctx && ctx.location && ctx.location.project && ctx.location.project.id);
  if (!projectID) throw new Error("worktree: projectID unavailable");

  function requireSurface() {
    if (!ctx || !ctx.worktree) {
      throw new Error("ctx.worktree is not available");
    }
    return ctx.worktree;
  }

  return {
    async create(name, from) {
      const surface = requireSurface();
      const args = {
        projectID,
        name: String(name),
      };
      const base = from ?? config.worktree_base;
      if (base !== undefined && base !== null) args.from = base;
      const result = await surface.create(args);
      return { directory: directoryOf(result) };
    },

    async remove(directory, force = false) {
      const surface = requireSurface();
      return surface.remove({ projectID, directory, force: Boolean(force) });
    },

    async list() {
      const surface = requireSurface();
      return surface.list({ projectID });
    },
  };
}
