// Cheapest image-capable chat model in one provider. Pure, no host imports.

const warned = new Set()
const num = (v) => (typeof v === "number" && Number.isFinite(v) ? v : Infinity)

// Base (non-tiered) price of a model; without one, the smallest context tier.
export function baseCost(model) {
  const cost = Array.isArray(model && model.cost) ? model.cost : []
  let c = cost.find((x) => x && !x.tier)
  if (!c && cost.length) c = [...cost].sort((a, b) => num(a?.tier?.size) - num(b?.tier?.size))[0]
  return { input: num(c && c.input), output: num(c && c.output), read: num(c && c.cache && c.cache.read) }
}

// Full candidate list, cheapest first, including zero-cost models.
export function visionModels(models, providerID) {
  const list = Array.isArray(models) ? models : Array.isArray(models && models.data) ? models.data : []
  const ok = list.filter(
    (m) =>
      m &&
      m.providerID === providerID &&
      m.enabled !== false &&
      (m.type ?? "chat") === "chat" &&
      !(m.experimental && m.experimental.speed) &&
      Array.isArray(m.capabilities && m.capabilities.input) &&
      m.capabilities.input.includes("image"),
  )
  if (!ok.length) {
    if (!warned.has(providerID)) {
      warned.add(providerID)
      console.warn(`[vision] no image-capable model in provider ${providerID}; keeping the caller's model`)
    }
    return []
  }
  ok.sort((a, b) => {
    const x = baseCost(a)
    const y = baseCost(b)
    return (
      x.input - y.input ||
      x.output - y.output ||
      x.read - y.read ||
      String(a.id ?? a.modelID ?? "").localeCompare(String(b.id ?? b.modelID ?? ""))
    )
  })
  return ok
}

export function pickVisionModel(models, providerID) {
  return visionModels(models, providerID)[0] ?? null
}
