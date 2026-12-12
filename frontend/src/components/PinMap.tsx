/** A map with numbered pins, from OpenStreetMap tiles: no map library. It
 *  fits every pin (and the searched place) in a 2:1 frame. */
import { useT } from "../lib/i18n"

const TILE = 256
const W = 768
const H = 384

export interface Pin { lat: number; lon: number; label: string; title: string }

/** Web Mercator pixel at zoom z. */
function px(lat: number, lon: number, z: number): [number, number] {
  const n = TILE * 2 ** z
  const s = Math.sin((Math.max(-85, Math.min(85, lat)) * Math.PI) / 180)
  return [((lon + 180) / 360) * n, (0.5 - Math.log((1 + s) / (1 - s)) / (4 * Math.PI)) * n]
}

export default function PinMap({ pins, center }: { pins: Pin[]; center?: { lat: number; lon: number } | null }) {
  const { t } = useT()
  const all = [...pins, ...(center ? [center] : [])]
  if (!pins.length) return null
  // the closest zoom that still shows every point with a margin
  let z = 15
  let pts = all.map((p) => px(p.lat, p.lon, z))
  const spread = () => {
    const xs = pts.map((p) => p[0])
    const ys = pts.map((p) => p[1])
    return [Math.min(...xs), Math.max(...xs), Math.min(...ys), Math.max(...ys)]
  }
  let [x0, x1, y0, y1] = spread()
  while (z > 1 && (x1 - x0 > W - 80 || y1 - y0 > H - 80)) {
    z--
    pts = all.map((p) => px(p.lat, p.lon, z))
    ;[x0, x1, y0, y1] = spread()
  }
  const left = (x0 + x1) / 2 - W / 2
  const top = (y0 + y1) / 2 - H / 2
  const n = 2 ** z
  const tiles: { x: number; y: number }[] = []
  for (let x = Math.floor(left / TILE); x <= Math.floor((left + W) / TILE); x++)
    for (let y = Math.max(0, Math.floor(top / TILE)); y <= Math.min(n - 1, Math.floor((top + H) / TILE)); y++)
      tiles.push({ x, y })
  const pct = (v: number, size: number) => `${(v / size) * 100}%`

  return (
    <div className="relative aspect-[2/1] w-full overflow-hidden rounded-2xl border border-zinc-200 bg-zinc-100">
      {tiles.map(({ x, y }) => (
        <img
          key={`${x}/${y}`}
          src={`https://tile.openstreetmap.org/${z}/${((x % n) + n) % n}/${y}.png`}
          alt=""
          loading="lazy"
          className="absolute max-w-none"
          style={{ left: pct(x * TILE - left, W), top: pct(y * TILE - top, H), width: pct(TILE, W), height: pct(TILE, H) }}
        />
      ))}
      {center && (() => {
        const [cx, cy] = px(center.lat, center.lon, z)
        return (
          <span
            className="absolute size-3 -translate-x-1/2 -translate-y-1/2 rounded-full border-2 border-white bg-zinc-900 shadow"
            style={{ left: pct(cx - left, W), top: pct(cy - top, H) }}
            title={t("Searched place")}
          />
        )
      })()}
      {pins.map((p) => {
        const [x, y] = px(p.lat, p.lon, z)
        return (
          <span
            key={p.label}
            className="absolute flex size-7 -translate-x-1/2 -translate-y-full items-center justify-center rounded-full border-2 border-white bg-brand-700 text-xs font-semibold text-white shadow-md"
            style={{ left: pct(x - left, W), top: pct(y - top, H) }}
            title={p.title}
          >
            {p.label}
          </span>
        )
      })}
      <a
        href="https://www.openstreetmap.org/copyright"
        target="_blank"
        rel="noreferrer"
        className="absolute bottom-0 end-0 bg-white/80 px-1.5 py-0.5 text-[10px] text-zinc-600"
      >
        © OpenStreetMap
      </a>
    </div>
  )
}
