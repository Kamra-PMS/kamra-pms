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
