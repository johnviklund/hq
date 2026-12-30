import * as React from "react"

/** Opt-in browser desktop notifications, kept in this browser's localStorage only, never in factories.yml. */
export type NotificationSupport = "unsupported" | "denied" | "default" | "granted"

const KEY = "hq-notifications"
const listeners = new Set<() => void>()

export function notificationSupport(): NotificationSupport {
  if (typeof window === "undefined" || typeof window.Notification !== "function") return "unsupported"
  const p = window.Notification.permission
  return p === "granted" || p === "denied" || p === "default" ? p : "unsupported"
}

function readStored(): boolean {
  try {
    return localStorage.getItem(KEY) === "on"
  } catch {
    return false
  }
}

type Snapshot = { stored: boolean; support: NotificationSupport }

let snapshot: Snapshot = { stored: readStored(), support: notificationSupport() }

function emit(next: Snapshot) {
  if (next.stored === snapshot.stored && next.support === snapshot.support) return
  snapshot = next
  listeners.forEach((l) => l())
}

export function refreshNotificationSupport() {
  const live = notificationSupport()
  const support = live === "default" && snapshot.support === "granted" ? "granted" : live
  emit({ stored: readStored(), support })
}

export function setNotificationsEnabled(on: boolean) {
  try {
    if (on) localStorage.setItem(KEY, "on")
    else localStorage.removeItem(KEY)
  } catch {
    // Storage blocked: the choice lasts until reload.
  }
  emit({ stored: on, support: notificationSupport() })
}

export async function enableNotifications(): Promise<boolean> {
  const sup = notificationSupport()
  if (sup === "unsupported" || sup === "denied") {
    emit({ stored: false, support: sup })
    return false
  }
  if (sup === "granted") {
    setNotificationsEnabled(true)
    return true
  }
  try {
    const result = await Promise.resolve(window.Notification.requestPermission())
    const nextSup: NotificationSupport =
      result === "granted" || result === "denied" || result === "default" ? result : notificationSupport()
    if (result === "granted") {
      try {
        localStorage.setItem(KEY, "on")
      } catch {
        // Storage blocked: the choice lasts until reload.
      }
      emit({ stored: true, support: nextSup })
      return true
    }
    emit({ stored: false, support: nextSup })
    return false
  } catch {
    emit({ stored: false, support: notificationSupport() })
    return false
  }
}

export function notificationsActive(): boolean {
  const live = notificationSupport()
  if (live === "unsupported" || live === "denied") return false
  return readStored() && (live === "granted" || snapshot.support === "granted")
}

const shown = new Set<Notification>()

/** Take back every notification still on the desktop: what it says may no longer be shown. */
export function closeNotifications() {
  shown.forEach((n) => n.close?.())
  shown.clear()
}

/** Fire one desktop notification for a session that just entered waiting while this tab is hidden. */
export function notifyWaitingSession(session: { id: string; title: string; body: string }, onOpen: (id: string) => void) {
  if (!notificationsActive() || !document.hidden) return
  try {
    const n = new window.Notification(session.title, { body: session.body, tag: `hq-waiting:${session.id}` })
    shown.add(n)
    n.onclose = () => shown.delete(n)
    n.onclick = () => {
      try {
        window.focus()
      } catch {
        // Ignore if the browser context refuses focus.
      }
      onOpen(session.id)
      n.close?.()
    }
  } catch {
    // Ignore browser notification errors so the page stays healthy.
  }
}

const subscribe = (l: () => void) => {
  listeners.add(l)
  return () => listeners.delete(l)
}

export function useNotifications() {
  const state = React.useSyncExternalStore(subscribe, () => snapshot)
  React.useEffect(() => {
    refreshNotificationSupport()
  }, [])
  const enabled = state.stored && state.support === "granted"
  return {
    enabled,
    support: state.support,
    setEnabled: async (want: boolean) => {
      if (!want) {
        setNotificationsEnabled(false)
        return
      }
      await enableNotifications()
    },
  }
}
