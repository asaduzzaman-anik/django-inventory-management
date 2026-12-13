import axios from "axios"
import { afterEach, describe, expect, it, vi } from "vitest"

import { apiAssetUrl, getRefreshToken, normalizeBaseUrl, refreshSession, setRefreshToken } from "./client.ts"

describe("API base URL", () => {
  it("strips trailing slashes", () => {
    expect(normalizeBaseUrl("https://api.example.com/api/v1/", false)).toBe("https://api.example.com/api/v1")
  })

  it("uses localhost in dev and same origin in production when unset", () => {
    expect(normalizeBaseUrl(undefined, true)).toBe("http://127.0.0.1:8000/api/v1")
    expect(normalizeBaseUrl("", false)).toBe("/api/v1")
  })

  it("puts relative media URLs on the API origin", () => {
    expect(apiAssetUrl("/media/p.jpg", "https://api.example.com/api/v1")).toBe("https://api.example.com/media/p.jpg")
    expect(apiAssetUrl("https://cdn.example.com/p.jpg", "https://api.example.com/api/v1")).toBe("https://cdn.example.com/p.jpg")
    expect(apiAssetUrl("/media/p.jpg", "/api/v1")).toBe("/media/p.jpg")
  })
})

function httpError(status?: number) {
  return Object.assign(new Error("request failed"), { response: status ? { status } : undefined })
}

describe("token refresh", () => {
  afterEach(() => {
    vi.restoreAllMocks()
    setRefreshToken(null)
  })

  it("keeps the session on a network error", async () => {
    setRefreshToken("old")
    vi.spyOn(axios, "post").mockRejectedValue(httpError())
    expect(await refreshSession()).toBeNull()
    expect(getRefreshToken()).toBe("old")
  })

  it("clears the session when the refresh token is rejected", async () => {
    setRefreshToken("old")
    vi.spyOn(axios, "post").mockRejectedValue(httpError(401))
    expect(await refreshSession()).toBeNull()
    expect(getRefreshToken()).toBeNull()
  })

  it("retries once with a token another tab rotated in", async () => {
    setRefreshToken("old")
    const post = vi.spyOn(axios, "post").mockImplementation(async (_url, body) => {
      if ((body as { refresh: string }).refresh === "old") {
        setRefreshToken("rotated")
        throw httpError(401)
      }
      return { data: { access: "new-access", refresh: "newest" } }
    })
    expect(await refreshSession()).toBe("new-access")
    expect(post).toHaveBeenCalledTimes(2)
    expect(post.mock.calls[0][0]).not.toContain("//auth")
    expect(getRefreshToken()).toBe("newest")
  })
})
