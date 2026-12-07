import { useEffect, useState } from "react"

import { login, requestPasswordReset, serverError } from "../lib/api"
import { asset } from "../lib/asset"
import { Button } from "../components/ui/button"
import { getSiteInfo, versionLabel } from "../lib/siteInfo"
import { getLang, setLang, type Lang } from "../lib/dir"
import { useOfferedLanguages, useT, t as translate } from "../lib/i18n"


const inputCls =
  "pms-input w-full rounded-[var(--radius-pms)] border border-zinc-300 bg-white px-3 py-2 text-base sm:text-sm " +
  "text-zinc-900 placeholder:text-zinc-500 " +
  "focus:outline-2 focus:outline-offset-1 focus:outline-brand-600"

const DEMO_ACCOUNTS = [
  { label: "System Admin", usr: "admin@kamra.local", pwd: "KamraAdmin1!" },
  { label: "Hotel Admin (GM)", usr: "gm@kamra.local", pwd: "KamraGM1!" },
  { label: "Front Desk", usr: "frontdesk@kamra.local", pwd: "KamraDesk1!" },
  { label: "Revenue", usr: "revenue@kamra.local", pwd: "KamraRev1!" },
  { label: "Finance", usr: "finance@kamra.local", pwd: "KamraFin1!" },
  { label: "Housekeeping", usr: "hk@kamra.local", pwd: "KamraHK1!" },
]

export default function Login(props: { onSuccess: () => void }) {
  const { t, lang } = useT()
  const langs = useOfferedLanguages()
  const [usr, setUsr] = useState("")
  const [pwd, setPwd] = useState("")
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [mode, setMode] = useState<"sign-in" | "forgot">("sign-in")
  const [resetSent, setResetSent] = useState(false)
  // Demo accounts only exist on the seeded demo site; hide them elsewhere.
  const [demoMode, setDemoMode] = useState(false)
  const [version, setVersion] = useState<string | null>(null)
  const [langState, setLangState] = useState<Lang>(lang || getLang())

  useEffect(() => {
    setLangState(lang)
  }, [lang])

  useEffect(() => {
    getSiteInfo().then((info) => {
      setDemoMode(Boolean(info.demo_mode))
      setVersion(versionLabel(info))
    })
  }, [])

  async function submit(u = usr, p = pwd) {
    setBusy(true)
    setError(null)
    try {
      await login(u, p)
      // Navigation + the production CSRF re-boot are handled by the /login
      // route (LoginPage.onSuccess).
      sessionStorage.removeItem("kamra_session_ended")
      props.onSuccess()
    } catch {
      setError(t("Wrong email, username, or password."))
    } finally {
      setBusy(false)
    }
  }

  async function sendReset() {
    if (!usr.trim()) return
    setBusy(true)
    setError(null)
    try {
      await requestPasswordReset(usr.trim())
      setResetSent(true)
    } catch (e) {
      setError(serverError(e))
    } finally {
      setBusy(false)
    }
  }

  const sessionEnded = sessionStorage.getItem("kamra_session_ended") === "1"

  return (
    <div
      className="flex min-h-[100dvh] flex-col items-center justify-center bg-[#f7f9fb] px-4 py-8 pb-[max(2rem,env(safe-area-inset-bottom))] pt-[max(2rem,env(safe-area-inset-top))]"
      style={{ colorScheme: "light" }}
    >
      <div className="fixed inset-x-0 top-0 h-[5px] bg-[#001828]" aria-hidden />
      <div className="w-full max-w-sm">
        {sessionEnded && mode === "sign-in" && (
          <p className="mb-4 rounded border border-[#fde68a] bg-[#fffbeb] px-4 py-2.5 text-center text-sm text-[#92400e]">
            {t("Your session ended. Sign in to pick up where you left off.")}
          </p>
        )}
        <div className="mb-6 flex flex-col items-center gap-2">
          <img src={asset("kamra-mark.svg")} alt="TravigoPMS" className="size-16" />
          <span
            className="text-2xl font-semibold tracking-[0.02em] text-[#001828]"
            style={{ fontFamily: '"Noto Sans Thai", "Noto Sans", ui-sans-serif, system-ui, sans-serif' }}
          >Travigo<span className="ml-1.5 align-middle text-[10px] font-semibold tracking-[0.4em] text-[#00A090]">
              PMS
            </span>
          </span>
          <label className="mt-1 flex items-center gap-2 text-xs text-[#6f7a71]">
            <span>{t("Language")}</span>
            <select
              className="rounded border border-[#E2E8F0] bg-white px-2 py-1 text-xs text-[#3f4941]"
              value={langState}
              onChange={(e) => {
                const next = e.target.value as Lang
                setLang(next)
                setLangState(next)
              }}
              aria-label={t("Language")}
            >
              {langs.map((l) => (
                <option key={l.code} value={l.code}>
                  {l.nativeLabel}
                </option>
              ))}
            </select>
          </label>
        </div>

        {mode === "sign-in" ? (
        <form
          className="space-y-3 rounded border border-[#E2E8F0] bg-[#ffffff] p-6"
          onSubmit={(e) => {
            e.preventDefault()
            submit()
          }}
        >
          <label className="block">
            <span className="mb-1 block text-xs font-medium text-[#3f4941]">
              {t("Email")}
            </span>
            <input
              className={inputCls}
              type="text"
              autoComplete="username"
              autoCapitalize="none"
              autoCorrect="off"
              spellCheck={false}
              value={usr}
              onChange={(e) => setUsr(e.target.value)}
              placeholder={t("you@hotel.com")}
            />
          </label>
          <label className="block">
            <span className="mb-1 flex items-center justify-between text-xs font-medium text-[#3f4941]">
              <span>{t("Password")}</span>
              <button
                type="button"
                className="font-medium text-[#00A090] hover:underline"
                onClick={() => {
                  setMode("forgot")
                  setError(null)
                  setResetSent(false)
                }}
              >
                {t("Forgot password?")}
              </button>
            </span>
            <input
              className={inputCls}
              type="password"
              autoComplete="current-password"
              value={pwd}
              onChange={(e) => setPwd(e.target.value)}
            />
          </label>

          {error && (
            <div className="rounded border border-[#ffdad6] bg-[#fff8f7] px-3 py-2 text-sm text-[#93000a]">
              {translate(error)}
            </div>
          )}

          <Button
            className="w-full justify-center rounded bg-[#00A090] py-2 text-white hover:bg-[#008072] focus-visible:outline-[#00A090]"
            disabled={busy || !usr || !pwd}
            type="submit"
          >
            {busy ? t("Signing in...") : t("Sign in")}
          </Button>
        </form>
        ) : (
        <form
          className="space-y-3 rounded border border-[#E2E8F0] bg-[#ffffff] p-6"
          onSubmit={(e) => {
            e.preventDefault()
            sendReset()
          }}
        >
          <h1 className="text-base font-semibold text-[#001828]">{t("Reset password")}</h1>
          <p className="text-sm text-[#6f7a71]">
            {t("Enter the email or username for your TravigoPMS account. If it is registered, we will send a reset link.")}
          </p>
          <label className="block">
            <span className="mb-1 block text-xs font-medium text-[#3f4941]">
              {t("Email")}
            </span>
            <input
              className={inputCls}
              type="text"
              autoComplete="username"
              autoCapitalize="none"
              autoCorrect="off"
              spellCheck={false}
              value={usr}
              onChange={(e) => setUsr(e.target.value)}
              placeholder={t("you@hotel.com")}
              required
            />
          </label>

          {error && (
            <div className="rounded border border-[#ffdad6] bg-[#fff8f7] px-3 py-2 text-sm text-[#93000a]">
              {translate(error)}
            </div>
          )}
          {resetSent && (
            <div className="rounded border border-[#bbf7d0] bg-[#f0fdf4] px-3 py-2 text-sm text-[#166534]">
              {t("If this email is registered with us, we have sent password reset instructions to it. Please check your inbox.")}
            </div>
          )}

          <Button
            className="w-full justify-center rounded bg-[#00A090] py-2 text-white hover:bg-[#008072]"
            disabled={busy || !usr.trim() || resetSent}
            type="submit"
          >
            {busy ? t("Sending…") : t("Send reset link")}
          </Button>
          <button
            type="button"
            className="w-full text-center text-sm text-[#6f7a71] hover:text-[#00A090]"
            onClick={() => {
              setMode("sign-in")
              setError(null)
              setResetSent(false)
            }}
          >
            {t("Back to sign in")}
          </button>
        </form>
        )}

        {demoMode && mode === "sign-in" && (
        <div className="mt-4 rounded border border-dashed border-[#bec9bf] p-4">
          <p className="mb-3 rounded bg-[#fffbeb] px-3 py-2 text-center text-xs leading-relaxed text-[#92400e]">
            {t("Shared playground, not a live hotel. Play data is wiped every night and the sample hotel is seeded again. Don't put real guests, payments or API keys here.")}
          </p>
          <p className="mb-2 text-center text-xs text-[#6f7a71]">
            {t("Demo accounts - one tap to try each role")}
          </p>
          <div className="grid grid-cols-2 gap-2">
            {DEMO_ACCOUNTS.map((a) => (
              <button
                key={a.usr}
                disabled={busy}
                onClick={() => submit(a.usr, a.pwd)}
                className="rounded border border-[#E2E8F0] bg-[#ffffff] px-2 py-1.5 text-xs font-medium text-[#3f4941] hover:border-[#00A090] hover:text-[#008072]"
              >
                {t(a.label)}
              </button>
            ))}
          </div>
        </div>
        )}
        {version && (
          <p className="mt-6 text-center text-[11px] text-[#6f7a71]">
            TravigoPMS v{version}
          </p>
        )}
      </div>
    </div>
  )
}
