/*  My shortcuts: every key the front desk has, changed by pressing the new one. */

import { useEffect, useState } from "react"
import { Printer } from "lucide-react"
import { useAuth } from "../lib/auth"
import { serverError } from "../lib/resource"
import { useT, t as translate } from "../lib/i18n"
import { cn } from "../lib/utils"
import { askFirst, topWindow } from "../lib/keyboard"
import { forgetBox, hasBox } from "../lib/cropMemory"
import { isMac, saveMyKeys, useMyKeys } from "../lib/myShortcuts"
import { ACTIONS, GROUPS, clashes, comboOf, keysOf, refusal, showKeys, swapped, withKeys, type MyKeys } from "../lib/shortcuts"
import { Button } from "./ui/button"
import { Sheet } from "./ui/sheet"

const Kbd = ({ children }: { children: string }) => (
  <kbd className="whitespace-nowrap rounded-md border border-zinc-300 bg-zinc-50 px-2 py-0.5 text-xs font-semibold text-zinc-700">{children}</kbd>
)

export default function ShortcutsPanel({ onClose }: { onClose: () => void }) {
  const { t } = useT()
  const { user } = useAuth()
  const mine = useMyKeys()
  const [changing, setChanging] = useState<string | null>(null)
  const [note, setNote] = useState<string | null>(null)
  const [box, setBox] = useState(hasBox)

  const fixed: [string, string][] = [
    ["Tab", t("Next box")],
    ["Esc", t("Close the window on top")],
    [t("Arrows"), t("Choose from a list")],
    ["Enter", t("ID photo: take it, crop it, use it")],
    ["C", t("ID photo: open the crop box where it was last used")],
    [t("Arrows"), t("ID photo: move the crop box")],
    ["+ / −", t("ID photo: resize the box, keeping its shape")],
    [`Shift + ${t("Arrows")}`, t("ID photo: move one side of the box")],
    ["U", t("ID photo: undo the crop")],
    ["R", t("ID photo: take it again")],
  ]

  async function save(next: MyKeys) {
    setNote(null)
    try {
      await saveMyKeys(next)
    } catch (e) {
      setNote(serverError(e))
    }
  }

  // while a key is being chosen, every press belongs to it
  useEffect(() => {
    if (!changing) return
    const id = changing
    const onKey = (e: KeyboardEvent) => {
      e.preventDefault()
      e.stopImmediatePropagation()
      if (e.repeat) return
      if (e.key === "Escape") return setChanging(null)
      const combo = comboOf(e, isMac)
      if (!combo) return
      const keys = showKeys(combo, isMac)
      const no = refusal(combo)
      if (no) {
        return setNote(no === "browser" ? t("{keys} belongs to the browser. Choose different keys.", { keys })
          : no === "till" ? t("{keys} is used on the restaurant till. Choose different keys.", { keys })
            : t("{keys} alone is needed for typing. Hold {alt} and press a letter.", { keys, alt: isMac ? "Option" : "Alt" }))
      }
      const hit = clashes(mine, id, combo)
      if (!hit.length) {
        setChanging(null)
        return void save(withKeys(mine, id, combo))
      }
      const next = swapped(mine, id, combo)
      const used = hit.map((a) => translate(a.label)).join(", ")
      if (!next) return setNote(t("{keys} is already used by: {used}. Choose different keys.", { keys, used }))
      setChanging(null)
      setNote(null)
      askFirst({
        title: t("Swap these keys?"),
        text: t("{keys} is used by: {used}. It gets {old} instead.", { keys, used, old: showKeys(keysOf(mine, id), isMac) }),
        yes: t("Swap"), go: () => void save(next),
      })
    }
    window.addEventListener("keydown", onKey, true)
    return () => window.removeEventListener("keydown", onKey, true)
  }) // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    topWindow()?.querySelector<HTMLElement>("[data-row]")?.focus()
  }, [])

  function print() {
    const w = window.open("", "_blank", "width=560,height=800")
    if (!w) return
    const row = (label: string, keys: string) => {
      const tr = w.document.createElement("tr")
      for (const text of [label, keys]) tr.appendChild(w.document.createElement("td")).textContent = text
      return tr
    }
    const add = (tag: string, text: string) => { w.document.body.appendChild(w.document.createElement(tag)).textContent = text }
    w.document.title = t("My shortcuts")
    w.document.dir = document.documentElement.dir
    w.document.head.appendChild(w.document.createElement("style")).textContent =
      "body{font:14px system-ui;padding:24px}table{width:100%;border-collapse:collapse}td{padding:5px 0;border-bottom:1px solid #ddd}td:last-child{text-align:end;font-weight:600}h2{font-size:15px;margin:18px 0 4px}"
    add("h1", t("My shortcuts"))
    for (const g of GROUPS) {
      add("h2", translate(g.label))
      const table = w.document.body.appendChild(w.document.createElement("table"))
      for (const a of ACTIONS.filter((x) => x.group === g.id)) table.appendChild(row(translate(a.label), showKeys(keysOf(mine, a.id), isMac)))
    }
    add("h2", t("Always the same"))
    const table = w.document.body.appendChild(w.document.createElement("table"))
    for (const [keys, label] of fixed) table.appendChild(row(label, keys))
    w.focus()
    w.print()
  }

  return (
    <Sheet wide keys={changing ? "capture" : "panel"} title={t("My shortcuts")}
      description={t("These belong to {user}, on every computer.", { user: user ?? "" })}
      onClose={onClose}
      footer={
        <div className="flex flex-wrap items-center gap-2">
          <Button variant="outline" disabled={!Object.keys(mine).length}
            onClick={() => askFirst({
              title: t("Reset your shortcuts?"), text: t("Every key goes back to the one Kamra came with."),
              yes: t("Reset"), safe: true, go: () => void save({}),
            })}>
            {t("Reset my shortcuts")}
          </Button>
          <Button variant="outline" disabled={!box} onClick={() => { forgetBox(); setBox(false) }}>
            {t("Forget this computer's crop box")}
          </Button>
          <Button className="ms-auto" onClick={print}><Printer className="size-4" aria-hidden />{t("Print the list")}</Button>
        </div>
      }>
      <p className="mb-4 text-sm text-zinc-600">
        {t("Choose an action with the up and down arrows, press Enter, then press the keys you want.")}
      </p>
      <p role="alert" className={cn("text-sm font-medium text-rose-700", note && "mb-3")}>{note}</p>
      <div data-list>
        {GROUPS.map((g) => (
          <section key={g.id} className="mb-5">
            <h3 className="mb-1 text-sm font-semibold text-zinc-900">{translate(g.label)}</h3>
            <ul className="divide-y divide-zinc-100">
              {ACTIONS.filter((a) => a.group === g.id).map((a) => (
                <li key={a.id} className={cn("flex flex-wrap items-center gap-3 px-2 py-2", changing === a.id && "rounded-lg bg-amber-50")}>
                  <span className="min-w-40 flex-1 text-sm text-zinc-800">{translate(a.label)}</span>
                  {changing === a.id
                    ? <span className="text-sm font-semibold text-amber-900">{t("Press the new keys now. Esc cancels.")}</span>
                    : <Kbd>{showKeys(keysOf(mine, a.id), isMac)}</Kbd>}
                  <Button variant="outline" data-row aria-label={t("Change the keys for: {action}", { action: translate(a.label) })}
                    onClick={() => { setNote(null); setChanging(a.id) }}>
                    {t("Change")}
                  </Button>
                </li>
              ))}
            </ul>
          </section>
        ))}
      </div>
      <section>
        <h3 className="mb-1 text-sm font-semibold text-zinc-900">{t("Always the same")}</h3>
        <ul className="divide-y divide-zinc-100">
          {fixed.map(([keys, label]) => (
            <li key={label} className="flex items-center gap-3 px-2 py-2">
              <span className="flex-1 text-sm text-zinc-800">{label}</span><Kbd>{keys}</Kbd>
            </li>
          ))}
        </ul>
      </section>
    </Sheet>
  )
}
