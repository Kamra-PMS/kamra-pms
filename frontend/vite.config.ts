import fs from "node:fs"
import path from "node:path"
import { fileURLToPath } from "node:url"
import react from "@vitejs/plugin-react"
import tailwindcss from "@tailwindcss/vite"
import { defineConfig } from "vite"

const rootDir = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..")
const envDevPath = path.join(rootDir, "deploy", ".env.dev")

function loadEnvDev(): Record<string, string> {
  if (!fs.existsSync(envDevPath)) return {}
  const out: Record<string, string> = {}
  for (const line of fs.readFileSync(envDevPath, "utf8").split("\n")) {
    const trimmed = line.trim()
    if (!trimmed || trimmed.startsWith("#")) continue
    const i = trimmed.indexOf("=")
    if (i <= 0) continue
    const key = trimmed.slice(0, i).trim()
    let val = trimmed.slice(i + 1).trim()
    if (
      (val.startsWith('"') && val.endsWith('"')) ||
      (val.startsWith("'") && val.endsWith("'"))
    ) {
      val = val.slice(1, -1)
    }
    out[key] = val
  }
  return out
}

const envDev = loadEnvDev()
const env = { ...envDev, ...process.env }

// Dev (`vite`): served at / on :5173, proxying /api to the Frappe bench.
// Build (`vite build`): emits into the Frappe app's public/ folder, which
// Frappe serves at /assets/kamra/frontend/. The served SPA mounts at /kamra
// (see the router basename in main.tsx and website_route_rules in hooks.py).
export default defineConfig(({ command }) => ({
  base: command === "build" ? "/assets/kamra/frontend/" : "/",
  plugins: [react(), tailwindcss()],
  build: {
    outDir: "../kamra/public/frontend",
    emptyOutDir: true,
    sourcemap: false,
    rollupOptions: {
      output: {
        // React and the router change far less often than app code: a
        // separate chunk stays cached in browsers across Kamra releases.
        manualChunks(id) {
          if (/node_modules\/(react|react-dom|react-router|react-router-dom|scheduler|cookie|set-cookie-parser)\//.test(id))
            return "vendor"
        },
      },
    },
  },
  server: {
    // Defaults from deploy/.env.dev; override with real process env if set.
    port: Number(env.KAMRA_DEV_PORT) || 5173,
    proxy: {
      "/api": {
        target: env.KAMRA_API_TARGET || "http://localhost:8000",
        headers: {
          Host:
            env.KAMRA_SITE_HOST ||
            env.FRAPPE_SITE_NAME_HEADER ||
            "kamra.localhost",
        },
      },
    },
  },
}))
