// Compatibility barrel for the split tool surface. Handlers live in ./tools/;
// binding/root helpers live in ./host/binding.js. Public names are preserved here.
export { registerTools } from "./tools/index.js";
export {
  headerFor,
  resetRootCache,
  resolveRoot,
  resolveRootSync,
} from "./tools/context.js";
export { autoAttachSession, canonicalBasis, worktreePermissions } from "./host/binding.js";
export { parseHeader, sanitize, worktreeIdFor } from "./ids.js";
