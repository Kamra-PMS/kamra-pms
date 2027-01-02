/** Downscale a picked image file to a JPEG data URL for upload.
 *
 * A phone camera original can be 5-12 MB; this keeps uploads small over hotel
 * wifi. The server re-encodes and sanitises every upload, so this is a UX
 * measure, not a security boundary. */
const MAX_FILE_BYTES = 25 * 1024 * 1024

function loadViaImageElement(file: File): Promise<HTMLImageElement> {
  return new Promise((resolve, reject) => {
    const url = URL.createObjectURL(file)
    const img = new Image()
    img.onload = () => {
      URL.revokeObjectURL(url)
      resolve(img)
    }
    img.onerror = () => {
      URL.revokeObjectURL(url)
      reject(new Error("Couldn't read that image. Choose a JPEG or PNG photo."))
    }
    img.src = url
  })
}

export async function toDownscaledDataUrl(
  file: File,
  maxEdge = 1600,
  quality = 0.8,
): Promise<string> {
  if (file.size > MAX_FILE_BYTES) {
    throw new Error("That image is too large. Choose a photo under 25 MB.")
  }
  let bitmap: ImageBitmap | null = null
  let image: HTMLImageElement | null = null
  if (typeof createImageBitmap === "function") {
    try {
      bitmap = await createImageBitmap(file)
    } catch {
      bitmap = null
    }
  }
  if (!bitmap) {
    try {
      image = await loadViaImageElement(file)
    } catch {
      throw new Error("Couldn't read that image. Choose a JPEG or PNG photo.")
    }
  }
  const source: CanvasImageSource = bitmap ?? image!
  const width = bitmap ? bitmap.width : (image?.naturalWidth ?? 0)
  const height = bitmap ? bitmap.height : (image?.naturalHeight ?? 0)
  if (!width || !height) {
    bitmap?.close?.()
    throw new Error("Couldn't read that image. Choose a JPEG or PNG photo.")
  }
  const scale = Math.min(1, maxEdge / Math.max(width, height))
  const canvas = document.createElement("canvas")
  canvas.width = Math.max(1, Math.round(width * scale))
  canvas.height = Math.max(1, Math.round(height * scale))
  try {
    const ctx = canvas.getContext("2d")
    if (!ctx) throw new Error("Couldn't read that image. Choose a JPEG or PNG photo.")
    // JPEG has no alpha: fill white so transparent PNGs don't turn black.
    ctx.fillStyle = "#ffffff"
    ctx.fillRect(0, 0, canvas.width, canvas.height)
    ctx.drawImage(source, 0, 0, canvas.width, canvas.height)
    return canvas.toDataURL("image/jpeg", quality)
  } finally {
    bitmap?.close?.()
  }
}
