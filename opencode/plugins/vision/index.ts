// vision - the only image path.
//
// A `vision` tool for text-only callers, plus automatic description of user
// image attachments. Descriptions ride a dedicated hidden session that is never
// mid-turn: prompt it with the image as a file attachment, wait for idle, then
// read the reply from its context. That replaced ctx.session.generate, whose
// media part crashed the host for every shape tried ("undefined is not an
// object (evaluating 'e.startsWith')"). The `context` hook materializes
// markers, caches descriptions and hands the text back to the text-only caller.
// Still images only; no provider HTTP.
import path from "node:path"
import { pathToFileURL } from "node:url"
import { Plugin } from "@opencode/plugin"
import { Error as ToolError } from "@opencode/plugin/promise/tool"

import { DEFAULT_DIR, markerFor, readImage } from "./src/media.js"
import { visionModels } from "./src/select.js"

const DIR = DEFAULT_DIR
const TIMEOUT_MS = 120_000
const PROMPT =
  "Describe the attached image in detail: content, layout, visible text, colors, and anything a text-only model would need to act on it."
const KEY = (sha: string) => "vision/desc/" + sha

// The model the context hook actually saw for this request. The session record
// can disagree with the request model, so the tool gate must not trust it.
const requestModel = new Map<string, any>()

export default Plugin.define({
  id: "vision",
  async setup(ctx) {
    const models = async () => {
      try {
        const r: any = await ctx.model.list()
        const list = r?.data ?? r
        return Array.isArray(list) ? list : []
      } catch {
        return []
      }
    }

    // A never-busy session for image descriptions, one per model, reused only
    // while its model still matches the candidate.
    const visionSession = async (providerID: string, pick: any) => {
      const key = "vision/session"
      const modelID = pick.modelID ?? pick.id
      const saved: any = await ctx.storage.get(key).catch(() => null)
      if (saved && saved.providerID === providerID && saved.modelID === modelID) {
        // Storage outlives the session itself, so a missing one just recreates.
        const live = await ctx.session.get({ sessionID: saved.id }).catch(() => null)
        if (live) return saved
      }
      if (saved?.id) await ctx.session.remove({ sessionID: saved.id }).catch(() => {})
      const model = { providerID, id: modelID }
      // "general" keeps the hidden session off the caller's agent; older hosts
      // reject it, so fall back to the bare model.
      let created: any
      try {
        created = await ctx.session.create({ title: "vision", agent: "general", model })
      } catch {
        created = await ctx.session.create({ title: "vision", model })
      }
      const rec = created?.data ?? created
      const info = { id: rec.id, providerID, modelID: model.id }
      await ctx.storage.set(key, info)
      return info
    }

    const infoFor = async (ref: any) => {
      if (!ref?.providerID || !ref?.id) return null
      const list = await models()
      return list.find((m: any) => m.providerID === ref.providerID && (m.id === ref.id || m.modelID === ref.id)) ?? null
    }

    const imageCapable = async (ref: any) => {
      const info = await infoFor(ref)
      return !!info?.capabilities?.input?.includes("image")
    }

    const providerFor = async (sessionID: string) => {
      const seen = requestModel.get(sessionID)?.providerID
      if (seen) return seen
      try {
        const s: any = await ctx.session.get({ sessionID })
        const rec = s?.data ?? s
        return rec?.model?.providerID ?? rec?.providerID
      } catch {
        return undefined
      }
    }

    // Last assistant text from a session's context.
    const lastText = (msgs: any[]) => {
      // Protocol messages are tagged `type`; older records use `role`.
      const last = [...msgs].reverse().find((m: any) => m?.type === "assistant" || m?.role === "assistant")
      const parts: any[] = Array.isArray(last?.parts) ? last.parts : Array.isArray(last?.content) ? last.content : []
      return String(
        typeof last?.text === "string" && last.text.trim()
          ? last.text
          : parts
              .filter((p: any) => p?.type === "text" && typeof p.text === "string")
              .map((p: any) => p.text)
              .join(""),
      ).trim()
    }

    // Describe on the hidden session: prompt with the image as a file, wait for
    // idle, then read the last assistant reply. ctx.session.generate crashed the
    // host with a media part ("e.startsWith"), so the file route is the only one.
    // At most three candidates are tried; the last working model goes first.
    const describe = async (sessionID: string, image: any, question?: string) => {
      const prompt = question ? `${PROMPT} Question: ${question}` : PROMPT
      const providerID = await providerFor(sessionID)
      const list: any[] = await visionModels(await models(), providerID)
      // Without a candidate there is no image-capable model to create with.
      if (!providerID || !list.length) throw new Error(`no image-capable model in provider ${providerID ?? "?"}`)
      const idOf = (m: any) => m.modelID ?? m.id
      const learnedKey = "vision/model/" + providerID
      const learned = await ctx.storage.get(learnedKey).catch(() => null)
      const at = list.findIndex((m) => idOf(m) === learned)
      if (at > 0) list.unshift(...list.splice(at, 1))
      let error: any
      for (const pick of list.slice(0, 3)) {
        let vs: any
        try {
          vs = await visionSession(providerID, pick)
          const uri = pathToFileURL(image.file).href
          await ctx.session.prompt({
            sessionID: vs.id,
            text: prompt,
            files: [{ uri, name: image.file.split(/[\\/]/).pop() }],
          })
          let timer: any
          await Promise.race([
            ctx.session.wait({ sessionID: vs.id }),
            new Promise((_, reject) => {
              timer = setTimeout(() => reject(new Error("vision timeout")), TIMEOUT_MS)
            }),
          ]).finally(() => clearTimeout(timer))
          const r: any = await ctx.session.context({ sessionID: vs.id })
          const msgs: any[] = Array.isArray(r) ? r : (r?.data ?? [])
          const text = lastText(msgs)
          if (!text) throw new Error("empty reply " + JSON.stringify(msgs.at(-1) ?? null).slice(0, 600))
          // A targeted question never overwrites the cached general description.
          if (!question) await ctx.storage.set(KEY(image.sha1), text).catch(() => {})
          await ctx.storage.set(learnedKey, idOf(pick)).catch(() => {})
          return text
        } catch (e: any) {
          // Drop the hidden session so the next candidate starts clean.
          if (vs?.id) await ctx.session.remove({ sessionID: vs.id }).catch(() => {})
          await ctx.storage.remove("vision/session").catch(() => {})
          error = e
        }
      }
      throw new Error(String(error?.message ?? error).slice(0, 600))
    }

    await ctx.session.hook("context", async (e: any) => {
      // Authoritative request model; the session record may name a different one.
      requestModel.set(e.sessionID, e.model)
      // An image-capable caller needs neither the marker nor the tool.
      if (await imageCapable(e.model)) {
        if (e.tools) delete e.tools["vision"]
        return
      }
      for (const m of e.messages ?? []) {
        if (m.role !== "user" || !Array.isArray(m.content)) continue
        const next: any[] = []
        let changed = false
        for (const p of m.content) {
          next.push(p)
          if (p?.type !== "media") continue
          const file = await markerFor(p.media?.source ?? p.source, DIR)
          if (!file) continue
          next.push({ type: "text", text: `[vision: ${file}]` })
          changed = true
          const img = await readImage(file, DIR)
          if (!img) continue
          let desc: any = await ctx.storage.get(KEY(img.sha1)).catch(() => null)
          if (typeof desc !== "string" || !desc) {
            try {
              desc = await describe(e.sessionID, img)
            } catch (err: any) {
              // A failed description must not break the caller's request.
              console.warn(`[vision] ${String(err?.message ?? err).slice(0, 400)}`)
              desc = null
            }
          }
          if (typeof desc === "string" && desc) next.push({ type: "text", text: `Image: ${desc}` })
        }
        if (changed) m.content = next
      }
    })

    await ctx.tool.transform((editor) => {
      editor.add({
        name: "vision",
        description:
          "Describe an image file for a text-only model: content, layout, visible text, colors. Do not use it when the model can see images itself.",
        input: {
          type: "object",
          properties: {
            image: {
              type: "string",
              description: "Absolute path, file:// URL, http(s) URL, or the path from a [vision: ...] marker",
            },
            question: { type: "string", description: "Optional specific question about the image" },
          },
          required: ["image"],
          additionalProperties: false,
        },
        async execute(args: any, context: any) {
          const input = String(args?.image ?? "").trim()
          if (!input) throw new ToolError({ message: "image is required" })

          // The session record is still the source of the working directory, but
          // never of the capability verdict.
          let session: any = null
          try {
            session = await ctx.session.get({ sessionID: context.sessionID })
          } catch {}
          const s = session?.data ?? session
          const dir = s?.location?.directory ?? s?.directory
          const file = path.isAbsolute(input) ? input : path.resolve(dir ?? ".", input)

          // Gate on the request model the context hook saw, not the session record.
          if (await imageCapable(requestModel.get(context.sessionID))) {
            throw new ToolError({ message: "This model can see images; the vision tool is for text-only models." })
          }
          const img = await readImage(file, DIR)
          if (!img) throw new ToolError({ message: `Cannot read image: ${file}` })

          const question = typeof args?.question === "string" ? args.question.trim() : ""
          if (!question) {
            const hit = await ctx.storage.get(KEY(img.sha1))
            if (typeof hit === "string" && hit) return { content: hit }
          }
          try {
            return { content: await describe(context.sessionID, img, question || undefined) }
          } catch (e: any) {
            throw new ToolError({ message: `Could not describe image: ${file} ${String(e?.message ?? e).slice(0, 400)}` })
          }
        },
      })
    })
  },
})
