/*  Where a guest came from when the link carries no tag: an AI assistant or a
    search engine, by the site that sent them. Anything else stays untagged. */

const SOURCES: [RegExp, string][] = [
  [/(^|\.)(chatgpt|openai)\.com$/, "chatgpt"],
  [/(^|\.)claude\.(ai|com)$/, "claude"],
  [/(^|\.)perplexity\.ai$/, "perplexity"],
  [/^gemini\.google\.com$/, "gemini"],
  [/^copilot\.microsoft\.com$/, "copilot"],
  [/(^|\.)meta\.ai$/, "meta-ai"],
  [/^(www\.)?google\.[a-z.]{2,6}$/, "google-search"],
  [/(^|\.)bing\.com$/, "bing-search"],
  [/(^|\.)duckduckgo\.com$/, "duckduckgo"],
]

export function referrerTag(referrer: string): string {
  let host = ""
  try {
    host = new URL(referrer).hostname
  } catch {
    return ""
  }
  return SOURCES.find(([site]) => site.test(host))?.[1] ?? ""
}
