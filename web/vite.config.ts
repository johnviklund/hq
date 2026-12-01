import path from "node:path"
import { fileURLToPath } from "node:url"
import tailwindcss from "@tailwindcss/vite"
import react from "@vitejs/plugin-react"
import { defineConfig } from "vite"

const here = path.dirname(fileURLToPath(import.meta.url))

// The build lands in the Python package, so the hq wheel ships the page and needs no Node.
export default defineConfig({
  plugins: [react(), tailwindcss()],
  resolve: { alias: { "@": path.resolve(here, "src") } },
  build: { outDir: path.resolve(here, "../cli/hq_web/dist"), emptyOutDir: true },
  server: { proxy: { "/api": "http://127.0.0.1:8765" } },
})
