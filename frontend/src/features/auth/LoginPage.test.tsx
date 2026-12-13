import { render, screen } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { MemoryRouter } from "react-router-dom"
import { beforeEach, describe, expect, it, vi } from "vitest"

import { AuthProvider } from "./AuthContext.tsx"
import { LoginPage, type DemoAccount } from "./LoginPage.tsx"

const loginRequest = vi.fn()
const fetchMe = vi.fn()

vi.mock("../../api/auth.ts", () => ({
  loginRequest: (...args: unknown[]) => loginRequest(...args),
  fetchMe: (...args: unknown[]) => fetchMe(...args),
  logoutRequest: vi.fn(),
}))

function renderLogin(demoAccount: DemoAccount | null = null) {
  return render(
    <MemoryRouter>
      <AuthProvider>
        <LoginPage demoAccount={demoAccount} />
      </AuthProvider>
    </MemoryRouter>,
  )
}

describe("login form", () => {
  beforeEach(() => {
    loginRequest.mockReset()
    fetchMe.mockReset()
  })

  it("requires a username and password", async () => {
    const user = userEvent.setup()
    renderLogin()
    await user.click(screen.getByRole("button", { name: "Sign in" }))
    expect(await screen.findByText("Username is required.")).toBeInTheDocument()
    expect(screen.getByText("Password is required.")).toBeInTheDocument()
    expect(loginRequest).not.toHaveBeenCalled()
  })

  it("shows the API detail when sign-in is rejected", async () => {
    loginRequest.mockRejectedValue({
      response: {
        data: {
          detail: "No active account found with the given credentials.",
          errors: {},
        },
      },
    })
    const user = userEvent.setup()
    renderLogin()
    await user.type(screen.getByLabelText("Username"), "ada")
    await user.type(screen.getByLabelText("Password"), "wrong-password")
    await user.click(screen.getByRole("button", { name: "Sign in" }))
    expect(await screen.findByRole("alert")).toHaveTextContent("No active account found with the given credentials.")
  })

  it("hides the demo button when no demo account is configured", () => {
    renderLogin()
    expect(screen.queryByRole("button", { name: "Try the demo" })).not.toBeInTheDocument()
  })

  it("signs in with the demo account", async () => {
    loginRequest.mockResolvedValue({
      access: "access",
      refresh: "refresh",
      user: { id: 1, username: "demo" },
    })
    fetchMe.mockResolvedValue({ id: 1, username: "demo" })
    const user = userEvent.setup()
    renderLogin({ username: "demo", password: "Demo-pass-2026" })
    expect(screen.getByText("Demo-pass-2026")).toBeInTheDocument()
    await user.click(screen.getByRole("button", { name: "Try the demo" }))
    expect(loginRequest).toHaveBeenCalledWith("demo", "Demo-pass-2026")
  })
})
