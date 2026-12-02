/** A browser names a printed or saved PDF after the page title, so the bill
 *  is printed under "<customer> - <DD-MM-YYYY>" (e.g. "Rajesh Kumar -
 *  27-11-2026.pdf") instead of the app's own title. */

/** Characters Windows and macOS refuse in a file name. */
const UNSAFE = /[\\/:*?"<>|]+/g

export function invoiceFileName(customer: string | null | undefined, isoDate: string | null | undefined) {
  const who = (customer ?? "").replace(UNSAFE, " ").replace(/\s+/g, " ").trim() || "Invoice"
  const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(isoDate ?? "")
  return m ? `${who} - ${m[3]}-${m[2]}-${m[1]}` : who
}

/** Print the page under `title`, then put the page title back. */
export function printAs(title: string) {
  const before = document.title
  const restore = () => {
    document.title = before
    window.removeEventListener("afterprint", restore)
  }
  window.addEventListener("afterprint", restore)
  document.title = title
  window.print()
}
