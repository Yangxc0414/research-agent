const siteBase = import.meta.env.VITE_SITE_BASE ?? (import.meta.env.DEV ? "/_site/" : "../");

export function siteHref(path = ""): string {
  return `${siteBase}${path}`;
}
