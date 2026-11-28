import test from "node:test"
import assert from "node:assert/strict"
import { baseCost, pickVisionModel, visionModels } from "../src/select.js"

const model = (id, extra = {}) => ({
  id,
  modelID: id,
  providerID: "p",
  enabled: true,
  type: "chat",
  capabilities: { tools: true, input: ["text", "image"], output: ["text"] },
  cost: [{ input: 1, output: 2, cache: { read: 0.1, write: 0.2 } }],
  ...extra,
})

test("picks the cheapest image model by input price", () => {
  const cheap = model("cheap", { cost: [{ input: 0.5, output: 2, cache: { read: 0, write: 0 } }] })
  const dear = model("dear", { cost: [{ input: 3, output: 1, cache: { read: 0, write: 0 } }] })
  assert.equal(pickVisionModel([dear, cheap], "p"), cheap)
})

test("breaks input ties by output, then cache read, then id", () => {
  const a = model("b", { cost: [{ input: 1, output: 1, cache: { read: 1, write: 0 } }] })
  const b = model("a", { cost: [{ input: 1, output: 1, cache: { read: 1, write: 0 } }] })
  assert.equal(pickVisionModel([a, b], "p").id, "a")
  const c = model("c", { cost: [{ input: 1, output: 1, cache: { read: 0.5, write: 0 } }] })
  assert.equal(pickVisionModel([a, c], "p").id, "c")
  const d = model("d", { cost: [{ input: 1, output: 0.5, cache: { read: 9, write: 0 } }] })
  assert.equal(pickVisionModel([c, d], "p").id, "d")
})

test("skips models that cannot take image input", () => {
  const blind = model("blind", { capabilities: { tools: true, input: ["text"], output: ["text"] } })
  assert.equal(pickVisionModel([blind], "p"), null)
})

test("skips another provider, disabled and speed variants", () => {
  const other = model("other", { providerID: "q" })
  const off = model("off", { enabled: false })
  const fast = model("fast", { experimental: { speed: { base: "x", id: "fast", faster: true } } })
  assert.equal(pickVisionModel([other, off, fast], "p"), null)
})

test("skips non-chat types", () => {
  assert.equal(pickVisionModel([model("emb", { type: "embedding" })], "p"), null)
})

test("baseCost prefers an untiered price and falls back to the smallest tier", () => {
  const tiered = model("t", {
    cost: [
      { tier: { type: "context", size: 200000 }, input: 3, output: 3, cache: { read: 3, write: 0 } },
      { tier: { type: "context", size: 100000 }, input: 7, output: 7, cache: { read: 7, write: 0 } },
    ],
  })
  assert.equal(baseCost(tiered).input, 7)

  const mixed = model("m", {
    cost: [
      { tier: { type: "context", size: 1000 }, input: 9, output: 9, cache: { read: 9, write: 0 } },
      { input: 2, output: 2, cache: { read: 2, write: 0 } },
    ],
  })
  assert.equal(baseCost(mixed).input, 2)
})

test("missing or NaN costs rank last", () => {
  const priced = model("priced", { cost: [{ input: 1, output: 1, cache: { read: 1, write: 0 } }] })
  const broken = model("broken", { cost: [{ input: NaN, output: Infinity, cache: { read: NaN, write: 0 } }] })
  const empty = model("empty", { cost: [] })
  assert.equal(baseCost(broken).input, Infinity)
  assert.equal(baseCost(empty).input, Infinity)
  assert.equal(pickVisionModel([broken, empty, priced], "p").id, "priced")
})

test("returns null and warns when a provider has no image model", () => {
  const orig = console.warn
  const seen = []
  console.warn = (msg) => seen.push(String(msg))
  try {
    const textOnly = model("x", { providerID: "nowarn-test", capabilities: { input: ["text"] } })
    assert.equal(pickVisionModel([textOnly], "nowarn-test"), null)
  } finally {
    console.warn = orig
  }
  assert.equal(seen.length, 1)
  assert.match(seen[0], /nowarn-test/)
})

test("visionModels returns every candidate sorted, zero-cost first", () => {
  const dear = model("dear", { cost: [{ input: 3, output: 1, cache: { read: 0, write: 0 } }] })
  const free = model("free", { cost: [{ input: 0, output: 0, cache: { read: 0, write: 0 } }] })
  const cheap = model("cheap", { cost: [{ input: 0.5, output: 2, cache: { read: 0, write: 0 } }] })
  const list = visionModels([free, dear, cheap], "p")
  assert.deepEqual(
    list.map((m) => m.id),
    ["free", "cheap", "dear"],
  )
  assert.equal(list.length, 3)
})

test("pickVisionModel still returns the first candidate", () => {
  const dear = model("dear", { cost: [{ input: 3, output: 1, cache: { read: 0, write: 0 } }] })
  const cheap = model("cheap", { cost: [{ input: 0.5, output: 2, cache: { read: 0, write: 0 } }] })
  assert.equal(pickVisionModel([dear, cheap], "p"), cheap)
  assert.equal(pickVisionModel([dear, cheap], "p"), visionModels([dear, cheap], "p")[0])
})

test("visionModels breaks zero-cost ties by id", () => {
  const zeta = model("zeta", { cost: [{ input: 0, output: 0, cache: { read: 0, write: 0 } }] })
  const alpha = model("alpha", { cost: [{ input: 0, output: 0, cache: { read: 0, write: 0 } }] })
  assert.deepEqual(
    visionModels([zeta, alpha], "p").map((m) => m.id),
    ["alpha", "zeta"],
  )
})
