// Pure helpers for the vision plugin: no host imports, node --test only.
import { mkdir, readFile, writeFile } from "node:fs/promises"
import { createHash } from "node:crypto"
import { tmpdir } from "node:os"
import path from "node:path"
import { fileURLToPath } from "node:url"

export const DEFAULT_DIR = path.join(tmpdir(), "vision")

const EXT = { "image/png": "png", "image/jpeg": "jpg", "image/jpg": "jpg", "image/webp": "webp", "image/gif": "gif" }
const BY_EXT = { png: "image/png", jpg: "image/jpeg", jpeg: "image/jpeg", webp: "image/webp", gif: "image/gif" }

export function ext(mime) {
  const m = String(mime || "").toLowerCase()
  if (EXT[m]) return EXT[m]
  return (m.split("/")[1] || "").replace(/[^a-z0-9]/gi, "") || "png"
}

export function sha1(buf) {
  return createHash("sha1").update(buf).digest("hex")
}

function sniff(buf) {
  if (buf.length >= 4 && buf[0] === 0x89 && buf[1] === 0x50 && buf[2] === 0x4e && buf[3] === 0x47) return "image/png"
  if (buf.length >= 3 && buf[0] === 0xff && buf[1] === 0xd8 && buf[2] === 0xff) return "image/jpeg"
  if (buf.length >= 6 && /^GIF8[79]a$/.test(buf.toString("latin1", 0, 6))) return "image/gif"
  if (buf.length >= 12 && buf.toString("latin1", 0, 4) === "RIFF" && buf.toString("latin1", 8, 12) === "WEBP") return "image/webp"
  return null
}

function mimeOf(file, buf) {
  return BY_EXT[path.extname(file).slice(1).toLowerCase()] || sniff(buf) || "image/png"
}

async function persist(buf, mime, dir) {
  const file = path.join(dir || DEFAULT_DIR, `img-${sha1(buf).slice(0, 16)}.${ext(mime)}`)
  await mkdir(path.dirname(file), { recursive: true })
  await writeFile(file, buf)
  return file
}

// A page source (base64 | bytes | url) to a local marker path. URLs stay URLs.
export async function markerFor(source, dir = DEFAULT_DIR) {
  try {
    const s = source
    if (!s) return null
    if (s.type === "base64" && typeof s.data === "string") {
      const buf = Buffer.from(s.data, "base64")
      if (!buf.length) return null
      return await persist(buf, s.mediaType || sniff(buf) || "image/png", dir)
    }
    if (s.type === "bytes" && s.data instanceof Uint8Array) {
      const buf = Buffer.from(s.data)
      if (!buf.length) return null
      return await persist(buf, s.mediaType || sniff(buf) || "image/png", dir)
    }
    if (s.type === "url" && typeof s.url === "string" && s.url) {
      return s.url.startsWith("file://") ? fileURLToPath(s.url) : s.url
    }
    return null
  } catch {
    return null
  }
}

// Read an absolute path, file:// URL or http(s) URL into bytes. Null on any failure.
export async function readImage(input, dir = DEFAULT_DIR) {
  const s = String(input ?? "").trim()
  if (!s) return null
  try {
    let bytes
    let mime
    let file
    if (/^https?:\/\//i.test(s)) {
      const res = await fetch(s)
      if (!res.ok) return null
      bytes = Buffer.from(await res.arrayBuffer())
      mime = (res.headers.get("content-type") || "").split(";")[0].trim() || sniff(bytes) || "image/png"
      file = await persist(bytes, mime, dir)
    } else {
      file = s.startsWith("file://") ? fileURLToPath(s) : s
      bytes = await readFile(file)
      mime = mimeOf(file, bytes)
    }
    if (!bytes.length) return null
    return { bytes, mime, sha1: sha1(bytes), file }
  } catch {
    return null
  }
}
