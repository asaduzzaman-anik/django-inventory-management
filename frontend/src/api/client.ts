import axios, { type AxiosError, type InternalAxiosRequestConfig } from "axios"

import type { ApiErrorBody } from "../types/api.ts"
import { queryClient } from "./queryClient.ts"

const REFRESH_KEY = "inventory.refresh"

let accessToken: string | null = null
let refreshing: Promise<string | null> | null = null
let onSessionExpired: (() => void) | null = null
let onAccessDenied: (() => void) | null = null
let onToast: ((message: string) => void) | null = null

// Strips trailing slashes. Without VITE_API_URL, dev talks to the local Django server and a
// production build calls the API on its own origin.
export function normalizeBaseUrl(value: string | undefined, dev: boolean) {
  const raw = (value ?? "").trim() || (dev ? "http://127.0.0.1:8000/api/v1" : "/api/v1")
  return raw.replace(/\/+$/, "")
}

export const API_BASE_URL = normalizeBaseUrl(import.meta.env.VITE_API_URL, import.meta.env.DEV)

// Turns a server-relative URL (such as /media/x.jpg) into one on the API's origin.
export function apiAssetUrl(url: string | null | undefined, base = API_BASE_URL) {
  if (!url) return ""
  if (!url.startsWith("/") || url.startsWith("//")) return url
  const origin = /^https?:\/\//i.test(base) ? new URL(base).origin : ""
  return `${origin}${url}`
}

export const api = axios.create({ baseURL: API_BASE_URL })

export function getAccessToken() {
  return accessToken
}

export function setAccessToken(token: string | null) {
  accessToken = token
}

export function getRefreshToken() {
  return localStorage.getItem(REFRESH_KEY)
}

export function setRefreshToken(token: string | null) {
  if (token) {
    localStorage.setItem(REFRESH_KEY, token)
  } else {
    localStorage.removeItem(REFRESH_KEY)
  }
}

export function setSessionHandlers(handlers: {
  onSessionExpired?: () => void
  onAccessDenied?: () => void
  onToast?: (message: string) => void
}) {
  onSessionExpired = handlers.onSessionExpired ?? null
  onAccessDenied = handlers.onAccessDenied ?? null
  onToast = handlers.onToast ?? null
}

export function toast(message: string) {
  onToast?.(message)
}

api.interceptors.request.use((config) => {
  if (accessToken) {
    config.headers.Authorization = `Bearer ${accessToken}`
  }
  return config
})

type Retriable = InternalAxiosRequestConfig & { _retry?: boolean }

export function refreshSession() {
  if (!refreshing) {
    refreshing = refreshAccess().finally(() => {
      refreshing = null
    })
  }
  return refreshing
}

async function refreshAccess(): Promise<string | null> {
  return refreshWith(getRefreshToken(), true)
}

async function refreshWith(refresh: string | null, allowRetry: boolean): Promise<string | null> {
  if (!refresh) {
    return null
  }
  try {
    const response = await axios.post(`${API_BASE_URL}/auth/refresh/`, { refresh })
    accessToken = response.data.access
    if (response.data.refresh) {
      setRefreshToken(response.data.refresh)
    }
    return accessToken
  } catch (error) {
    const status = (error as AxiosError).response?.status
    if (status !== 400 && status !== 401) {
      // Network failure or server error: keep the session and let the caller fail this request.
      return null
    }
    const stored = getRefreshToken()
    if (stored && stored !== refresh) {
      // Another tab rotated the token first. Try once with the one it saved.
      return allowRetry ? refreshWith(stored, false) : null
    }
    accessToken = null
    setRefreshToken(null)
    return null
  }
}

const WRITE_METHODS = new Set(["post", "put", "patch", "delete"])

// Stock, order and document writes can create notifications server-side, so refresh the bell.
export function refreshesNotifications(method: string | undefined, url: string | undefined) {
  const path = url ?? ""
  return WRITE_METHODS.has((method ?? "").toLowerCase()) && !path.includes("/auth/") && !path.includes("notifications")
}

api.interceptors.response.use(
  (response) => {
    if (refreshesNotifications(response.config.method, response.config.url)) {
      void queryClient.invalidateQueries({ queryKey: ["notifications"] })
    }
    return response
  },
  async (error: AxiosError<ApiErrorBody>) => {
    const original = error.config as Retriable | undefined
    const url = original?.url ?? ""
    const status = error.response?.status

    if (
      status === 401 &&
      original &&
      !original._retry &&
      !url.includes("/auth/login/") &&
      !url.includes("/auth/refresh/")
    ) {
      original._retry = true
      const next = await refreshSession()
      if (next) {
        original.headers.Authorization = `Bearer ${next}`
        return api(original)
      }
      if (!getRefreshToken()) {
        onSessionExpired?.()
      }
      return Promise.reject(error)
    }

    if (status === 403 && !url.includes("/auth/")) {
      onAccessDenied?.()
      return Promise.reject(error)
    }

    const fieldErrors = error.response?.data?.errors ?? {}
    const detail = error.response?.data?.detail
    if (status && status !== 401 && !Object.keys(fieldErrors).length && detail) {
      toast(detail)
    }
    return Promise.reject(error)
  },
)
