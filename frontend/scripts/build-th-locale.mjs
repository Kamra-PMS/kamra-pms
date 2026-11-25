#!/usr/bin/env node
/**
 * Build locales/th.json from vi.json keys (English source strings).
 * Applies glossary first, then MyMemory for the rest (cached, resumable).
 */
import fs from "node:fs"
import path from "node:path"
import { fileURLToPath } from "node:url"

const __dirname = path.dirname(fileURLToPath(import.meta.url))
const root = path.join(__dirname, "..")
const viPath = path.join(root, "src/i18n/locales/vi.json")
const outPath = path.join(root, "src/i18n/locales/th.json")
const cachePath = path.join(root, "scripts/.th-translate-cache.json")
const glossaryPath = path.join(root, "scripts/i18n-thai-glossary.json")

const glossary = JSON.parse(fs.readFileSync(glossaryPath, "utf8"))
const vi = JSON.parse(fs.readFileSync(viPath, "utf8"))
const keys = Object.keys(vi)
const cache = fs.existsSync(cachePath)
  ? JSON.parse(fs.readFileSync(cachePath, "utf8"))
  : {}

const out = fs.existsSync(outPath) ? JSON.parse(fs.readFileSync(outPath, "utf8")) : {}

function sleep(ms) {
  return new Promise((r) => setTimeout(r, ms))
}

async function translateRemote(text) {
  if (cache[text]) return cache[text]
  const q = encodeURIComponent(text.slice(0, 450))
  const url = `https://api.mymemory.translated.net/get?q=${q}&langpair=en|th`
  const res = await fetch(url)
  if (!res.ok) throw new Error(`HTTP ${res.status}`)
  const data = await res.json()
  const translated = data?.responseData?.translatedText
  if (!translated || typeof translated !== "string") throw new Error("empty translation")
  // MyMemory returns the source when quota is exhausted
  if (translated === text && text.length > 20) {
    throw new Error("quota or untranslated")
  }
  cache[text] = translated
  return translated
}

let done = 0
let remote = 0
let gloss = 0
const pending = []

for (const key of keys) {
  if (Object.hasOwn(out, key) && out[key] && out[key] !== key) {
    done++
    continue
  }
  if (Object.hasOwn(glossary, key)) {
    out[key] = glossary[key]
    gloss++
    done++
    continue
  }
  if (cache[key]) {
    out[key] = cache[key]
    done++
    continue
  }
  pending.push(key)
}

console.log(`keys=${keys.length} done=${done} glossary=${gloss} pending=${pending.length}`)

const limit = Number(process.env.TH_TRANSLATE_LIMIT || pending.length)
let failed = 0
for (let i = 0; i < Math.min(limit, pending.length); i++) {
  const key = pending[i]
  try {
    out[key] = await translateRemote(key)
    remote++
    done++
  } catch (err) {
    failed++
    // keep English as last resort so the key exists
    out[key] = key
    if (failed <= 5) console.warn("fail", key.slice(0, 60), err.message)
    if (failed > 30) {
      console.warn("too many failures, stopping remote translate")
      break
    }
  }
  if ((i + 1) % 25 === 0) {
    fs.writeFileSync(cachePath, JSON.stringify(cache))
    fs.writeFileSync(outPath, JSON.stringify(out, null, 2) + "\n")
    console.log(`progress ${i + 1}/${Math.min(limit, pending.length)} remote=${remote}`)
  }
  await sleep(350)
}

// Re-apply glossary on top (wins over machine translation)
for (const [k, v] of Object.entries(glossary)) {
  out[k] = v
}

fs.writeFileSync(cachePath, JSON.stringify(cache))
fs.writeFileSync(outPath, JSON.stringify(out, null, 2) + "\n")
console.log(`wrote ${outPath} entries=${Object.keys(out).length} remote=${remote} failed=${failed}`)
