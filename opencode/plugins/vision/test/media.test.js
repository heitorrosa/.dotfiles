import test from "node:test"
import assert from "node:assert/strict"
import { mkdtemp, readFile, writeFile } from "node:fs/promises"
import { tmpdir } from "node:os"
import path from "node:path"
import { pathToFileURL } from "node:url"
import { ext, markerFor, readImage, sha1 } from "../src/media.js"

// Smallest real PNG (1x1).
const PNG = Buffer.from(
  "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==",
  "base64",
)

const tmp = () => mkdtemp(path.join(tmpdir(), "vision-test-"))

test("sha1 matches the known digest of 'abc'", () => {
  assert.equal(sha1(Buffer.from("abc")), "a9993e364706816aba3e25717850c26c9cd0d89d")
})

test("ext maps known mimes and falls back to the subtype", () => {
  assert.equal(ext("image/png"), "png")
  assert.equal(ext("image/jpeg"), "jpg")
  assert.equal(ext("image/jpg"), "jpg")
  assert.equal(ext("image/webp"), "webp")
  assert.equal(ext("image/gif"), "gif")
  assert.equal(ext("image/bmp"), "bmp")
  assert.equal(ext(""), "png")
})

test("markerFor base64 writes a sha-named file and returns its path", async () => {
  const dir = await tmp()
  const file = await markerFor({ type: "base64", data: PNG.toString("base64"), mediaType: "image/png" }, dir)
  assert.equal(file, path.join(dir, `img-${sha1(PNG).slice(0, 16)}.png`))
  assert.deepEqual(await readFile(file), PNG)
})

test("markerFor bytes writes the same file", async () => {
  const dir = await tmp()
  const file = await markerFor({ type: "bytes", data: new Uint8Array(PNG), mediaType: "image/png" }, dir)
  assert.equal(file, path.join(dir, `img-${sha1(PNG).slice(0, 16)}.png`))
  assert.deepEqual(await readFile(file), PNG)
})

test("markerFor url returns file paths decoded and http urls untouched", async () => {
  const local = await markerFor({ type: "url", url: pathToFileURL(path.join(tmpdir(), "a.png")).href })
  assert.equal(path.basename(local), "a.png")
  assert.equal(await markerFor({ type: "url", url: "https://example.com/x.png" }), "https://example.com/x.png")
})

test("markerFor rejects empty and unknown sources", async () => {
  assert.equal(await markerFor(null), null)
  assert.equal(await markerFor({ type: "base64", data: "" }), null)
  assert.equal(await markerFor({ type: "bytes", data: new Uint8Array() }), null)
  assert.equal(await markerFor({ type: "url", url: "" }), null)
  assert.equal(await markerFor({ type: "nope" }), null)
})

test("readImage reads an absolute path with mime, sha1 and the same file", async () => {
  const dir = await tmp()
  const file = path.join(dir, "x.png")
  await writeFile(file, PNG)
  const got = await readImage(file)
  assert.equal(got.file, file)
  assert.equal(got.mime, "image/png")
  assert.equal(got.sha1, sha1(PNG))
  assert.deepEqual(Buffer.from(got.bytes), PNG)
})

test("readImage reads a file:// URL", async () => {
  const dir = await tmp()
  const file = path.join(dir, "y.png")
  await writeFile(file, PNG)
  const got = await readImage(pathToFileURL(file).href)
  assert.equal(got.file, file)
  assert.equal(got.sha1, sha1(PNG))
})

test("readImage sniffs bytes when the extension is unknown", async () => {
  const dir = await tmp()
  const file = path.join(dir, "blob.bin")
  await writeFile(file, PNG)
  assert.equal((await readImage(file)).mime, "image/png")
})

test("readImage returns null for a missing file and empty input", async () => {
  assert.equal(await readImage(path.join(tmpdir(), "definitely-missing-vision.png")), null)
  assert.equal(await readImage(""), null)
  assert.equal(await readImage(null), null)
})
