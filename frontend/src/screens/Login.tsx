import { KeyRound } from "lucide-react"
import { useEffect, useState } from "react"

import {
  login, loginWithCode, requestPasswordReset, serverError, signInOptions, ssoStartUrl,
  type CodeStep, type SignInOptions,
} from "../lib/api"
import { asset } from "../lib/asset"
import { Button } from "../components/ui/button"
import { getSiteInfo, versionLabel } from "../lib/siteInfo"
import { getLang, setLang, type Lang } from "../lib/dir"
import { useOfferedLanguages, useT, t as translate } from "../lib/i18n"


const inputCls =
  "w-full rounded border border-[#E2E8F0] bg-[#ffffff] px-3 py-2 text-sm " +
  "text-[#191c1e] placeholder:text-[#6f7a71] " +
  "focus:outline-2 focus:outline-offset-1 focus:outline-[#1E7B4F]"

const DEMO_ACCOUNTS = [
  { label: "System Admin", usr: "admin@kamra.local", pwd: "KamraAdmin1!" },
  { label: "Hotel Admin (GM)", usr: "gm@kamra.local", pwd: "KamraGM1!" },
  { label: "Front Desk", usr: "frontdesk@kamra.local", pwd: "KamraDesk1!" },
  { label: "Revenue", usr: "revenue@kamra.local", pwd: "KamraRev1!" },
  { label: "Finance", usr: "finance@kamra.local", pwd: "KamraFin1!" },
  { label: "Housekeeping", usr: "hk@kamra.local", pwd: "KamraHK1!" },
]

export default function Login(props: {
  onSuccess: () => void
  /** Where a provider sign-in comes back to; this screen when not said. */
  returnTo?: string
}) {
  const { t, lang } = useT()
  const langs = useOfferedLanguages()
  const [usr, setUsr] = useState("")
  const [pwd, setPwd] = useState("")
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [mode, setMode] = useState<"sign-in" | "forgot" | "code">("sign-in")
  const [step, setStep] = useState<CodeStep | null>(null)
  const [code, setCode] = useState("")
  const [resetSent, setResetSent] = useState(false)
  // Demo accounts only exist on the seeded demo site; hide them elsewhere.
  const [demoMode, setDemoMode] = useState(false)
  const [version, setVersion] = useState<string | null>(null)
  const [langState, setLangState] = useState<Lang>(lang || getLang())
  // null until known, so a site without passwords never flashes the form
  const [signIn, setSignIn] = useState<SignInOptions | null>(null)
  const returnTo = props.returnTo || window.location.pathname + window.location.search

  useEffect(() => {
    signInOptions().then(setSignIn)
  }, [])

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
      const next = await login(u, p)
      if (next) {
        // two-step sign-in: the password was right, now the authenticator code
        setStep(next)
        setCode("")
        setMode("code")
        return
      }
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

  function startAgain() {
    setMode("sign-in")
    setStep(null)
    setCode("")
    setPwd("")
  }

  async function submitCode() {
    if (!step) return
    setBusy(true)
    setError(null)
    try {
      await loginWithCode(step.tmpId, code.trim())
      sessionStorage.removeItem("kamra_session_ended")
      props.onSuccess()
    } catch (e) {
      // Frappe keeps the step for three minutes; after that the password is needed again
      if (/expired/i.test(String((e as { body?: string })?.body ?? (e as Error)?.message ?? ""))) {
        startAgain()
        setError(t("That took too long. Sign in again."))
      } else {
        setCode("")
        setError(t("That code is not right. Check the app and try again."))
      }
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
      className="flex min-h-[100dvh] flex-col items-center justify-center bg-[#f7f9fb] px-4"
      style={{ colorScheme: "light" }}
    >
      <div className="fixed inset-x-0 top-0 h-[5px] bg-[#1C3F38]" aria-hidden />
      <div className="w-full max-w-sm">
        {sessionEnded && mode === "sign-in" && (
          <p className="mb-4 rounded border border-[#fde68a] bg-[#fffbeb] px-4 py-2.5 text-center text-sm text-[#92400e]">
            {t("Your session ended. Sign in to pick up where you left off.")}
          </p>
        )}
        <div className="mb-6 flex flex-col items-center gap-2">
          <img src={asset("kamra-mark.svg")} alt="Kamra" className="size-16" />
          <span
            className="text-2xl font-semibold tracking-[0.02em] text-[#1C3F38]"
            style={{ fontFamily: "Montserrat, ui-sans-serif, system-ui, sans-serif" }}
          >
            kamra
            <span className="ml-1.5 align-middle text-[10px] font-semibold tracking-[0.4em] text-[#1E7B4F]">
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

        {mode === "code" ? (
        <form
          className="space-y-3 rounded border border-[#E2E8F0] bg-[#ffffff] p-6"
          onSubmit={(e) => {
            e.preventDefault()
            submitCode()
          }}
        >
          <h1 className="text-base font-semibold text-[#1C3F38]">{t("Enter the 6-digit code")}</h1>
          <p className="text-sm text-[#6f7a71]">
            {signIn?.code_by_email
              ? step?.mailFailed
                ? t("We could not email your code. Ask your hotel admin to check the site's email settings.")
                : t("We emailed you a 6-digit code. Enter it here. Keep this page open.")
              : step?.mailFailed
              ? t("We could not email your set-up link. Ask your hotel admin to check the site's email settings.")
              : step?.firstTime
              ? t("First time here: we emailed you a link to set up your authenticator app. Open it, scan the QR code, then enter the code the app shows. Keep this page open.")
              : t("Open your authenticator app and enter the code it shows for Kamra.")}
          </p>
          <label className="block">
            <span className="mb-1 block text-xs font-medium text-[#3f4941]">{t("Code")}</span>
            <input
              className={inputCls + " text-center text-lg tracking-[0.4em]"}
              type="text"
              inputMode="numeric"
              autoComplete="one-time-code"
              pattern="[0-9]*"
              maxLength={6}
              autoFocus
              dir="ltr"
              value={code}
              onChange={(e) => setCode(e.target.value.replace(/\D/g, ""))}
            />
          </label>

          {error && (
            <div className="rounded border border-[#ffdad6] bg-[#fff8f7] px-3 py-2 text-sm text-[#93000a]" role="alert">
              {translate(error)}
            </div>
          )}

          <Button
            className="w-full justify-center rounded bg-[#1E7B4F] py-2 text-white hover:bg-[#00613a] focus-visible:outline-[#1E7B4F]"
            disabled={busy || code.length !== 6}
            type="submit"
          >
            {busy ? t("Signing in...") : t("Sign in")}
          </Button>
          <p className="text-center text-xs text-[#6f7a71]">
            {signIn?.code_by_email
              ? t("No email? Check spam, or start again for a new code.")
              : t("Lost your phone? Ask your hotel admin to reset two-step sign-in for you.")}
          </p>
          <button
            type="button"
            className="w-full text-center text-sm text-[#6f7a71] hover:text-[#1E7B4F]"
            onClick={() => {
              startAgain()
              setError(null)
            }}
          >
            {t("Start again")}
          </button>
        </form>
        ) : mode === "sign-in" ? (
        signIn && (
        <div className="space-y-3 rounded border border-[#E2E8F0] bg-[#ffffff] p-6">
          {signIn.providers.map((p) => (
            <a
              key={p.name}
              href={ssoStartUrl(p.name, returnTo)}
              className="flex w-full items-center justify-center gap-2 rounded border border-[#bec9bf] bg-white px-3 py-2 text-sm font-medium text-[#1C3F38] hover:border-[#1E7B4F] hover:text-[#00613a] focus-visible:outline-2 focus-visible:outline-offset-1 focus-visible:outline-[#1E7B4F]"
            >
              {p.icon ? (
                <img src={p.icon} alt="" className="size-4 shrink-0" />
              ) : (
                <KeyRound className="size-4 shrink-0" aria-hidden="true" />
              )}
              {t("Sign in with {name}", { name: p.label })}
            </a>
          ))}
          {signIn.providers.length > 0 && (
            <p className="text-center text-xs text-[#6f7a71]">
              {t("Two-step verification is done by your provider, not by Kamra.")}
            </p>
          )}
          {signIn.providers.length > 0 && signIn.password_login && (
            <div className="flex items-center gap-3 text-xs text-[#6f7a71]">
              <span className="h-px flex-1 bg-[#E2E8F0]" />
              {t("or")}
              <span className="h-px flex-1 bg-[#E2E8F0]" />
            </div>
          )}
          {!signIn.password_login && signIn.other_ways && (
            <a
              href={`/login?${new URLSearchParams({ "redirect-to": returnTo })}`}
              className="block text-center text-sm font-medium text-[#1E7B4F] hover:underline"
            >
              {t("Other ways to sign in")}
            </a>
          )}
          {!signIn.password_login && !signIn.other_ways && signIn.providers.length === 0 && (
            <p className="text-sm text-[#3f4941]">
              {t("Password sign-in is turned off and no other way to sign in is set up. Ask your administrator.")}
            </p>
          )}
          {signIn.password_login && (
          <form
            className="space-y-3"
            onSubmit={(e) => {
              e.preventDefault()
              submit()
            }}
          >
            <label className="block">
              <span className="mb-1 block text-xs font-medium text-[#3f4941]">
                {t("Email or username")}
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
                placeholder={t("Administrator or you@hotel.com")}
              />
            </label>
            <label className="block">
              <span className="mb-1 flex items-center justify-between text-xs font-medium text-[#3f4941]">
                <span>{t("Password")}</span>
                <button
                  type="button"
                  className="font-medium text-[#1E7B4F] hover:underline"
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
              className="w-full justify-center rounded bg-[#1E7B4F] py-2 text-white hover:bg-[#00613a] focus-visible:outline-[#1E7B4F]"
              disabled={busy || !usr || !pwd}
              type="submit"
            >
              {busy ? t("Signing in...") : t("Sign in")}
            </Button>
          </form>
          )}
        </div>
        )
        ) : (
        <form
          className="space-y-3 rounded border border-[#E2E8F0] bg-[#ffffff] p-6"
          onSubmit={(e) => {
            e.preventDefault()
            sendReset()
          }}
        >
          <h1 className="text-base font-semibold text-[#1C3F38]">{t("Reset password")}</h1>
          <p className="text-sm text-[#6f7a71]">
            {t("Enter the email or username for your Kamra account. If it is registered, we will send a reset link.")}
          </p>
          <label className="block">
            <span className="mb-1 block text-xs font-medium text-[#3f4941]">
              {t("Email or username")}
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
              placeholder={t("Administrator or you@hotel.com")}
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
            className="w-full justify-center rounded bg-[#1E7B4F] py-2 text-white hover:bg-[#00613a]"
            disabled={busy || !usr.trim() || resetSent}
            type="submit"
          >
            {busy ? t("Sending…") : t("Send reset link")}
          </Button>
          <button
            type="button"
            className="w-full text-center text-sm text-[#6f7a71] hover:text-[#1E7B4F]"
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

        {demoMode && mode === "sign-in" && signIn?.password_login && (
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
                className="rounded border border-[#E2E8F0] bg-[#ffffff] px-2 py-1.5 text-xs font-medium text-[#3f4941] hover:border-[#1E7B4F] hover:text-[#00613a]"
              >
                {t(a.label)}
              </button>
            ))}
          </div>
        </div>
        )}
        {version && (
          <p className="mt-6 text-center text-[11px] text-[#6f7a71]">
            Kamra PMS v{version}
          </p>
        )}
      </div>
    </div>
  )
}
