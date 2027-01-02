/** Where the ID lies under this computer's camera: the last crop box used.
 * Kept on the computer, not with the person, because the camera is the desk's. */

import { readBox, type CropBox } from "./crop"

const KEY = "kamra_id_crop_box"

export function savedBox(): CropBox | null {
  try { return readBox(localStorage.getItem(KEY)) } catch { return null }
}
export const hasBox = () => savedBox() !== null
export function rememberBox(b: CropBox) {
  try { localStorage.setItem(KEY, JSON.stringify(b)) } catch { /* private mode: lasts for this picture */ }
}
export function forgetBox() {
  try { localStorage.removeItem(KEY) } catch { /* nothing kept */ }
}
