/** The box someone drags over a picture to crop it. Everything is a share of
 * the picture (0 to 1), so it holds at any screen size. */
export interface CropBox { x: number; y: number; w: number; h: number }
export interface Point { x: number; y: number }

/** A pointer's place on the picture, held inside its edges. */
export function pointOn(rect: { left: number; top: number; width: number; height: number },
  clientX: number, clientY: number): Point {
  const share = (v: number, size: number) => (size > 0 ? Math.min(1, Math.max(0, v / size)) : 0)
  return { x: share(clientX - rect.left, rect.width), y: share(clientY - rect.top, rect.height) }
}

/** The box between where the drag began and where it is now, in any direction. */
export function boxBetween(a: Point, b: Point): CropBox {
  return { x: Math.min(a.x, b.x), y: Math.min(a.y, b.y), w: Math.abs(a.x - b.x), h: Math.abs(a.y - b.y) }
}

/** A click or a slip of the hand is not a crop. */
export function bigEnough(b: CropBox): boolean {
  return b.w >= 0.05 && b.h >= 0.05
}

/** The box in the picture's own pixels, never outside it. */
export function cropPixels(b: CropBox, width: number, height: number) {
  const x = Math.min(width - 1, Math.round(b.x * width))
  const y = Math.min(height - 1, Math.round(b.y * height))
  return {
    x, y,
    w: Math.max(1, Math.min(width - x, Math.round(b.w * width))),
    h: Math.max(1, Math.min(height - y, Math.round(b.h * height))),
  }
}

const SMALLEST = 0.05
const within = (v: number, low: number, high: number) => Math.min(high, Math.max(low, v))

/** A box in the middle, shaped like an ID card (85.6 x 54 mm). */
export function cardBox(width: number, height: number): CropBox {
  let w = 0.5
  let h = (w * width * 54) / 85.6 / height
  if (h > 0.8) { w = (w * 0.8) / h; h = 0.8 }
  return { x: (1 - w) / 2, y: (1 - h) / 2, w, h }
}

/** Slide the box, held inside the picture. */
export function moveBox(b: CropBox, dx: number, dy: number): CropBox {
  return { ...b, x: within(b.x + dx, 0, 1 - b.w), y: within(b.y + dy, 0, 1 - b.h) }
}

/** Grow or shrink the box around its middle, keeping its shape. */
export function scaleBox(b: CropBox, by: number): CropBox {
  const f = within(by, Math.max(SMALLEST / b.w, SMALLEST / b.h), Math.min(1 / b.w, 1 / b.h))
  const w = b.w * f
  const h = b.h * f
  return moveBox({ x: b.x + (b.w - w) / 2, y: b.y + (b.h - h) / 2, w, h }, 0, 0)
}

/** Move only the right or bottom side. */
export function stretchBox(b: CropBox, dw: number, dh: number): CropBox {
  return { ...b, w: within(b.w + dw, SMALLEST, 1 - b.x), h: within(b.h + dh, SMALLEST, 1 - b.y) }
}

/** The box this computer kept, or null when it is missing or makes no sense. */
export function readBox(saved: string | null): CropBox | null {
  try {
    const b = JSON.parse(saved ?? "null") as CropBox | null
    const ok = b && [b.x, b.y, b.w, b.h].every((n) => Number.isFinite(n) && n >= 0) &&
      bigEnough(b) && b.x + b.w <= 1.0001 && b.y + b.h <= 1.0001
    return ok ? { x: b.x, y: b.y, w: b.w, h: b.h } : null
  } catch {
    return null
  }
}
