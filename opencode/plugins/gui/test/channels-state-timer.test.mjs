// Timer singleton across hot reload. Run: node test/channels-state-timer.test.mjs
import assert from "node:assert/strict"

const timers = new Map()
const cleared = []
let next = 1
globalThis.setInterval = (fn) => {
  const id = next++
  timers.set(id, fn)
  return id
}
globalThis.clearInterval = (id) => {
  cleared.push(id)
  timers.delete(id)
}
globalThis.window = {}

const { configureChannels } = await import("../src/channels-state.ts")

const api = {
  snapshot: async () => ({ channels: [], messages: {} }),
  post: async () => ({}),
  markRead: async () => ({}),
}

const stop1 = configureChannels(api)
const first = globalThis.window.__channelsTimer
assert.ok(first, "first configure stores its timer on window")

const stop2 = configureChannels(api)
const second = globalThis.window.__channelsTimer
assert.notEqual(second, first, "second configure replaces the timer")
assert.ok(cleared.includes(first), "second configure clears the previous timer")

stop1()
assert.equal(globalThis.window.__channelsTimer, second, "stale disposer leaves the new timer alone")

stop2()
assert.equal(globalThis.window.__channelsTimer, undefined, "current disposer clears the window slot")

console.log("\n4/4 passed")
