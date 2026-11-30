// Subagent result parsing helpers.

/**
 * True when a subagent tool result reports a finished foreground run, i.e. it
 * carries state="completed" / "state":"completed" / state=completed. Background
 * and live results use a different state and must stay "running".
 */
export function completedResult(result) {
  const seen = new Set();
  const visit = (value, depth) => {
    if (value == null || depth > 5) return false;
    if (typeof value === "string") {
      return /(?:^|[^A-Za-z])state["']?\s*[:=]\s*["']?completed["']?(?:$|[^A-Za-z])/i.test(value);
    }
    if (Array.isArray(value)) return value.some((item) => visit(item, depth + 1));
    if (typeof value === "object") {
      if (seen.has(value)) return false;
      seen.add(value);
      if (value.state === "completed") return true;
      for (const key of Object.keys(value)) {
        if (visit(value[key], depth + 1)) return true;
      }
      // Fallback for encodings the recursive walk does not see (custom
      // toString-shapes, escaped JSON text).
      try {
        return /(?:^|[^A-Za-z])state["']?\s*[:=]\s*["']?completed["']?(?:$|[^A-Za-z])/i.test(
          JSON.stringify(value),
        );
      } catch {
        return false;
      }
    }
    return false;
  };
  return visit(result, 0);
}

/** Pull a session id out of a subagent tool result (string, array, or object). */
export function extractSessionId(result) {
  const seen = new Set();
  const visit = (value, depth) => {
    if (value == null || depth > 5) return null;
    if (typeof value === "string") {
      const keyed = /["']?(?:session_?id|sessionID)["']?\s*[:=]\s*["']?(ses_[A-Za-z0-9]+)/i.exec(value);
      if (keyed) return keyed[1];
      const bare = /\b(ses_[A-Za-z0-9]+)\b/.exec(value);
      if (bare) return bare[1];
      const trimmed = value.trim();
      if ((trimmed.startsWith("{") && trimmed.endsWith("}")) || (trimmed.startsWith("[") && trimmed.endsWith("]"))) {
        try {
          return visit(JSON.parse(trimmed), depth + 1);
        } catch {
          return null;
        }
      }
      return null;
    }
    if (Array.isArray(value)) {
      for (const item of value) {
        const found = visit(item, depth + 1);
        if (found) return found;
      }
      return null;
    }
    if (typeof value === "object") {
      if (seen.has(value)) return null;
      seen.add(value);
      for (const key of ["sessionID", "sessionId", "session_id"]) {
        const candidate = value[key];
        if (typeof candidate === "string" && candidate) return candidate;
      }
      for (const key of ["text", "value", "sessionID"]) {
        if (typeof value[key] === "string") {
          const found = visit(value[key], depth + 1);
          if (found) return found;
        }
      }
      for (const key of ["metadata", "content", "parts", "result", "data", "output"]) {
        if (value[key] != null) {
          const found = visit(value[key], depth + 1);
          if (found) return found;
        }
      }
      return null;
    }
    return null;
  };
  return visit(result, 0);
}
