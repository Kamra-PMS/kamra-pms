/*  The notification sound: one short file, played for a new order or any
    other alert. A browser will not play audio until the page has been touched
    once, so `unlockSound` primes it on the first tap or key press; before
    that a play simply does nothing rather than throwing. Bursts are thinned
    (a channel sounds at most once per window) so fifty imported bookings do
    not ring for a minute. The switches live in lib/notifications.ts. */

import url from "../assets/sounds/notification.mp3"
import { getPref } from "./notifications"

export type Channel = "general" | "pos"

// the kitchen is a rush, the desk is a trickle: the window differs
const WINDOW_MS: Record<Channel, number> = { general: 4000, pos: 1200 }
const lastAt: Record<Channel, number> = { general: 0, pos: 0 }

let audio: HTMLAudioElement | null = null
function el(): HTMLAudioElement {
  if (!audio) {
    audio = new Audio(url)
    audio.preload = "auto"
    audio.volume = 0.85
  }
  return audio
}

function play() {
  try {
    const a = el()
    a.currentTime = 0
    void a.play().catch(() => { /* not unlocked yet, or the tab is muted: stay quiet */ })
  } catch { /* no audio support */ }
}

/** Sound the alert if this channel's switch is on. Returns whether it played. */
export function playAlert(channel: Channel): boolean {
  if (!getPref(channel === "pos" ? "pos" : "sound")) return false
  const now = Date.now()
  if (now - lastAt[channel] < WINDOW_MS[channel]) return false
  lastAt[channel] = now
  play()
  return true
}

/*  The kitchen's alarm for a ticket that has waited too long. Its own tone,
    made with Web Audio rather than the notification file, so a cook can tell
    it from a new order, and the two never restart or cut each other off. */
let ctx: AudioContext | null = null
let alarm: { stop: () => void } | null = null

function audioCtx(): AudioContext | null {
  if (!ctx) {
    const AC = window.AudioContext
      ?? (window as unknown as { webkitAudioContext?: typeof AudioContext }).webkitAudioContext
    if (!AC) return null
    try { ctx = new AC() } catch { return null }
  }
  return ctx
}

/** Sound the alarm for `ms` if this channel's switch is on: two-tone beeps,
    high then low. Returns whether it started. */
export function playAlarm(channel: Channel, ms = 6000): boolean {
  if (!getPref(channel === "pos" ? "pos" : "sound")) return false
  const c = audioCtx()
  if (!c) return false
  stopAlarm()
  void c.resume().catch(() => { /* not unlocked yet: stay quiet */ })
  try {
    const gain = c.createGain()
    gain.gain.value = 0
    gain.connect(c.destination)
    const osc = c.createOscillator()
    osc.type = "square"
    osc.connect(gain)
    const t0 = c.currentTime + 0.05
    const end = t0 + ms / 1000
    for (let t = t0, k = 0; t < end - 0.2; t += 0.25, k++) {
      osc.frequency.setValueAtTime(k % 2 ? 660 : 990, t)
      gain.gain.setValueAtTime(0.15, t)
      gain.gain.setValueAtTime(0, t + 0.18)
    }
    osc.start(t0)
    osc.stop(end)
    const done = () => {
      try { osc.stop() } catch { /* already stopped */ }
      osc.disconnect()
      gain.disconnect()
    }
    const me = { stop: done }
    osc.onended = () => { if (alarm === me) alarm = null; done() }
    alarm = me
  } catch {
    return false
  }
  return true
}

/** Stop an alarm that is sounding (the kitchen switched sound off). */
export function stopAlarm() {
  const a = alarm
  alarm = null
  a?.stop()
}

/** For the "Test sound" button: plays regardless of the switches. */
export function previewSound() { play() }

let armed = false
/** Prime audio on the first touch of the page, then stop listening. */
export function unlockSound() {
  if (armed) return
  armed = true
  const prime = () => {
    try {
      const a = el()
      a.muted = true
      void a.play().then(() => { a.pause(); a.currentTime = 0; a.muted = false })
        .catch(() => { a.muted = false })
    } catch { /* ignore */ }
    void audioCtx()?.resume().catch(() => { /* ignore */ })
    window.removeEventListener("pointerdown", prime)
    window.removeEventListener("keydown", prime)
  }
  window.addEventListener("pointerdown", prime)
  window.addEventListener("keydown", prime)
}
