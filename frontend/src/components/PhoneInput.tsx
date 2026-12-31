import { useEffect, useRef, useState } from "react"
import { useT } from "../lib/i18n"
import { PHONE_DIAL_CODES, dialForCountry, isMaskedContact, isPhoneComplete, joinPhone, phoneLengthForDial, splitPhone } from "../lib/phone"

/**
 * Default to the hotel's calling code, allowing a guest or booker to use any
 * international code. `value`/`onChange` stay fully qualified for storage.
 */
export default function PhoneInput(props: {
  value: string
  country?: string | null
  onChange: (phone: string) => void
  placeholder?: string
}) {
  const { t } = useT()
  const [selection, setSelection] = useState({ country: props.country, dial: "" })
  const stored = splitPhone(props.value, props.country)
  // Remember a selection even before a number is entered or after it is cleared.
  const dial = props.value
    ? stored.dial
    : (selection.country === props.country && selection.dial) || dialForCountry(props.country)
  const local = stored.local
  const { min, max } = phoneLengthForDial(dial)
  const waiting = useRef(false)
  useEffect(() => {
    if (!waiting.current || !dial || !/^\d/.test(props.value)) return
    waiting.current = false
    props.onChange(joinPhone(dial, local))
    // eslint-disable-next-line react-hooks/exhaustive-deps -- only when the code becomes known
  }, [dial])
  const invalid = !!props.value.trim() && !isPhoneComplete(props.value, props.country)
  const outsideRange = local.length < min || local.length > max
  if (isMaskedContact(props.value)) {
    // the role hides guest contact: show what is on file, keep it as it is
    return (
      <input
        dir="ltr"
        readOnly
        aria-label={t("Phone")}
        title={t("Your role hides guest phone and email.")}
        className="w-full rounded-lg border border-zinc-200 bg-zinc-50 px-3.5 py-2.5 text-base text-zinc-500"
        value={props.value}
      />
    )
  }

  function changeNumber(raw: string) {
    if (/^\s*(\+|00)/.test(raw)) {
      const pasted = splitPhone(raw, props.country)
      setSelection({ country: props.country, dial: pasted.dial })
      props.onChange(pasted.dial ? joinPhone(pasted.dial, pasted.local) : raw)
    } else {
      setSelection({ country: props.country, dial })
      // No code known yet (the hotel is still loading): keep the bare digits.
      // A "+" here would read an Indian 99641… as +996 (Kyrgyzstan).
      waiting.current = !dial
      props.onChange(joinPhone(dial, raw))
    }
  }
  return (
    <>
      <div
        dir="ltr"
        className={
          "@container flex items-center gap-1.5 rounded-lg border bg-white pl-3.5 " +
          "focus-within:outline-2 focus-within:outline-offset-1 " +
          (invalid
            ? "border-rose-300 focus-within:outline-rose-500"
            : "border-zinc-300 focus-within:outline-brand-600")
        }
      >
        <select
          aria-label={t("Country calling code")}
          aria-invalid={invalid && !dial}
          title={t("Country calling code")}
          autoComplete="tel-country-code"
          // as wide as the code itself, in every browser: a fixed width cut the number's last digits
          className="shrink-0 bg-transparent py-2.5 text-base tabular-nums text-zinc-600 focus:outline-none"
          // inline: index.css gives every select 2.25rem for an arrow, more than the code itself
          style={{ width: dial ? `calc(${dial.length + 1}ch + 1.1rem)` : "5rem", paddingInlineEnd: "1rem", backgroundPosition: "right center", backgroundSize: "0.8rem" }}
          value={dial}
          onChange={(e) => {
            const nextDial = e.target.value
            setSelection({ country: props.country, dial: nextDial })
            props.onChange(joinPhone(nextDial, local))
          }}
        >
          <option value="" disabled>{t("Select")}</option>
          {PHONE_DIAL_CODES.map((code) => (
            <option key={code} value={code}>+{code}</option>
          ))}
        </select>
        <input
          type="tel"
          inputMode="numeric"
          autoComplete="tel-national"
          aria-label={t("Phone")}
          aria-invalid={invalid}
          className="w-full min-w-0 bg-transparent py-2.5 pr-3.5 text-base focus:outline-none"
          value={local}
          // Full international paste/autofill can change the selected code.
          // Keep all digits so an oversized number can be corrected, not truncated.
          onChange={(e) => changeNumber(e.target.value)}
          placeholder={props.placeholder ? t(props.placeholder) : dial === "91" ? "91488 69914" : t("Mobile number")}
        />
        {/* narrow boxes (check-in, booker) drop the counter; the hint below still gives the length */}
        <span className="hidden shrink-0 pr-3.5 text-xs tabular-nums text-zinc-400 @[17rem]:inline">
          {local.length}/{max}
        </span>
      </div>
      {invalid && (
        <p className="mt-1.5 text-xs text-rose-600">
          {!dial
            ? t("Select a calling code.")
            : !outsideRange
              ? t("Check the phone number and calling code.")
              : min === max
                ? t("+{v0} numbers are {v1} digits.", { v0: String(dial), v1: String(min) })
                : t("+{v0} numbers are {v1}-{v2} digits.", { v0: String(dial), v1: String(min), v2: String(max) })}
        </p>
      )}
    </>
  )
}
