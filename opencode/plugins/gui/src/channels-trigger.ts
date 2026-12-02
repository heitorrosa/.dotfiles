// ---- trigger detection -----------------------------------------------------
// A trigger is the token that ends at the caret. The brief fixes the caret at
// the end of the value, so callers may omit it.
export type ComposerTrigger =
  | { kind: "member"; start: number; end: number; query: string }
  | { kind: "channel"; start: number; end: number; query: string }
  | { kind: "command"; start: number; end: number; query: string }

const hasSpace = (s: string): boolean => /\s/.test(s)

export function detectTrigger(value: string, caret = value.length): ComposerTrigger | null {
  const head = value.slice(0, caret)
  // "/" commands are the whole message and exist only at position 0.
  if (head.startsWith("/") && !hasSpace(head.slice(1))) {
    return { kind: "command", start: 0, end: caret, query: head.slice(1) }
  }
  // "#" channel switch only when the token starts at position 0.
  if (head.startsWith("#") && !hasSpace(head.slice(1))) {
    return { kind: "channel", start: 0, end: caret, query: head.slice(1) }
  }
  // "@" member picker at start or after whitespace, no whitespace in the token.
  const at = head.lastIndexOf("@")
  if (at >= 0 && (at === 0 || hasSpace(head[at - 1]))) {
    const query = head.slice(at + 1)
    if (!hasSpace(query)) return { kind: "member", start: at, end: caret, query }
  }
  return null
}

export const tokenKey = (t: ComposerTrigger): string => `${t.kind}:${t.start}:${t.query}`
