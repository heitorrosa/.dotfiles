// 15-case detectTrigger test. Run: node test/channels-trigger.test.mjs
import assert from "node:assert/strict"
import { detectTrigger } from "../src/channels-trigger.ts"

const kinds = (v, caret) => detectTrigger(v, caret)
let n = 0
const ok = (name, fn) => {
  fn()
  n++
  console.log(`ok ${n} - ${name}`)
}

ok("empty value is null", () => assert.equal(kinds(""), null))
ok("/ alone is a command at 0", () => assert.deepEqual(kinds("/"), { kind: "command", start: 0, end: 1, query: "" }))
ok("/mem is a command query mem", () => assert.deepEqual(kinds("/mem"), { kind: "command", start: 0, end: 4, query: "mem" }))
ok("/members now has a space after / and is null", () => assert.equal(kinds("/members now"), null))
ok("# alone is a channel at 0", () => assert.deepEqual(kinds("#"), { kind: "channel", start: 0, end: 1, query: "" }))
ok("#gen is a channel query gen", () => assert.deepEqual(kinds("#gen"), { kind: "channel", start: 0, end: 4, query: "gen" }))
ok("#gen extra has a space and is null", () => assert.equal(kinds("#gen extra"), null))
ok("hello #gen is not a channel (# must be at 0)", () => assert.equal(kinds("hello #gen"), null))
ok("@ alone is a member at 0", () => assert.deepEqual(kinds("@"), { kind: "member", start: 0, end: 1, query: "" }))
ok("@al is a member query al", () => assert.deepEqual(kinds("@al"), { kind: "member", start: 0, end: 3, query: "al" }))
ok("hi @al is a member after a space", () => assert.deepEqual(kinds("hi @al"), { kind: "member", start: 3, end: 6, query: "al" }))
ok("@all is a member query all", () => assert.deepEqual(kinds("@all"), { kind: "member", start: 0, end: 4, query: "all" }))
ok("hi@al is not a member (@ must follow start or space)", () => assert.equal(kinds("hi@al"), null))
ok("hi @al more is null (space inside token)", () => assert.equal(kinds("hi @al more"), null))
ok("caret before the @ hides it", () => assert.equal(kinds("hi @al", 2), null))

console.log(`\n${n}/15 passed`)
