import * as React from "react"

/** The person's choice; "system" follows the OS. Kept in this browser only, like any page preference. */
export type Theme = "light" | "dark" | "system"

// index.html reads the same key before the page paints, so a reload never flashes the wrong theme.
const KEY = "hq-theme"
const media = window.matchMedia("(prefers-color-scheme: dark)")
const listeners = new Set<() => void>()

function read(): Theme {
  try {
    const v = localStorage.getItem(KEY)
    return v === "light" || v === "dark" ? v : "system"
  } catch {
    return "system"
  }
}

let current = read()

function apply() {
  const dark = current === "dark" || (current === "system" && media.matches)
  const root = document.documentElement
  root.classList.toggle("dark", dark)
  root.style.colorScheme = dark ? "dark" : "light"
}

export function setTheme(theme: Theme) {
  current = theme
  try {
    if (theme === "system") localStorage.removeItem(KEY)
    else localStorage.setItem(KEY, theme)
  } catch {
    // Storage blocked: the choice lasts until reload.
  }
  apply()
  listeners.forEach((l) => l())
}

// Follow the OS while on "system", whether or not a switcher is on screen.
media.addEventListener("change", () => current === "system" && apply())
apply()

const subscribe = (l: () => void) => {
  listeners.add(l)
  return () => listeners.delete(l)
}

/** The current theme and its setter. */
export function useTheme() {
  const theme = React.useSyncExternalStore(subscribe, () => current)
  return [theme, setTheme] as const
}
