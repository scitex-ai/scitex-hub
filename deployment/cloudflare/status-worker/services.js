// status.scitex.ai: which addresses are checked, which answer counts as working,
// and who sees them. Pure data and one pure function, no imports.
//
// `shown: true`  a service people outside use. It has a row, a strip and a
//                percentage on the page, and it alone decides the headline.
// `shown: false` checked and recorded as before, but not on the page: an outsider
//                cannot use it, and its outages made the whole site look dead.
//
// An address stays in the store after it leaves this list. Never reuse one for
// something else.

const HUB = "scitex.ai";

export const SERVICES = [
  { url: "https://scitex.ai/", en: "Website", ja: "ウェブサイト", shown: true, host: HUB },
  { url: "https://scitex.ai/auth/login/", en: "Sign in", ja: "ログイン", shown: true, host: HUB },
  { url: "https://scitex.ai/apps/store/", en: "Apps", ja: "アプリ", shown: true, host: HUB },
  { url: "https://git.scitex.ai/", en: "Git hosting", ja: "Git ホスティング", shown: true, host: "git.scitex.ai" },
  { url: "https://scitex.ai/pricing/", en: "Pricing", ja: "料金", shown: true, host: HUB },
  // The website's address leads here, so it would be the same row twice.
  { url: "https://scitex.ai/landing/", en: "Landing", ja: "ランディング", shown: false, host: HUB },
  // Both answer strangers with a sign-in wall in front of them, so a check from
  // outside sees the wall and not the service. `any` says that no more is claimed.
  { url: "https://stag.scitex.ai/", en: "Staging", ja: "検証環境", shown: false, any: true },
  { url: "https://openalex.scitex.ai/health", en: "OpenAlex local", ja: "OpenAlex ローカル", shown: false, any: true },
  { url: "https://umami.scitex.ai/", en: "Analytics", ja: "アクセス解析", shown: false, any: true },
];

export const SHOWN = SERVICES.filter((s) => s.shown);

// Days recorded before each day said which addresses it had checked. The list was
// the same on all of them, so these addresses count from the first day; any other
// counts from the first day that names it.
export const CHECKED_FROM_THE_START = [
  "https://scitex.ai/",
  "https://scitex.ai/landing/",
  "https://scitex.ai/pricing/",
  "https://scitex.ai/auth/login/",
  "https://scitex.ai/apps/store/",
  "https://scitex.ai/apps/cards/",
  "https://git.scitex.ai/",
  "https://stag.scitex.ai/",
  "https://umami.scitex.ai/",
  "https://openalex.scitex.ai/health",
];

// Whether an answer is the expected one: the page itself (200), at the service's
// own address or, for a page that needs an account, at the sign-in of the same
// site. "Not found" is an answer, but not the page.
export function isExpected(service, status, finalUrl) {
  if (service.any) return status > 0 && status < 500;
  if (status !== 200) return false;
  try {
    return new URL(finalUrl || service.url).host === service.host;
  } catch {
    return false;
  }
}
