import { zodResolver } from "@hookform/resolvers/zod"
import { useState } from "react"
import { useForm } from "react-hook-form"
import { useNavigate } from "react-router-dom"

import { Button } from "../../components/ui/Button.tsx"
import { Input } from "../../components/ui/Input.tsx"
import { apiDetail } from "../../utils/apiError.ts"
import { useAuth } from "./AuthContext.tsx"
import { loginSchema, type LoginValues } from "./schemas.ts"

export type DemoAccount = { username: string; password: string }

// Set both at build time to offer the shared read-only demo login on the sign-in page.
const DEMO_ACCOUNT: DemoAccount | null =
  import.meta.env.VITE_DEMO_USERNAME && import.meta.env.VITE_DEMO_PASSWORD
    ? { username: import.meta.env.VITE_DEMO_USERNAME, password: import.meta.env.VITE_DEMO_PASSWORD }
    : null

export function LoginPage({ demoAccount = DEMO_ACCOUNT }: { demoAccount?: DemoAccount | null }) {
  const { login } = useAuth()
  const navigate = useNavigate()
  const [formError, setFormError] = useState("")
  const [demoPending, setDemoPending] = useState(false)
  const {
    register,
    handleSubmit,
    formState: { errors, isSubmitting },
  } = useForm<LoginValues>({
    resolver: zodResolver(loginSchema),
    defaultValues: { username: "", password: "" },
  })

  async function signIn(username: string, password: string) {
    setFormError("")
    try {
      await login(username, password)
      navigate("/", { replace: true })
    } catch (error) {
      setFormError(apiDetail(error))
    }
  }

  async function onSubmit(values: LoginValues) {
    await signIn(values.username, values.password)
  }

  async function onDemo() {
    if (!demoAccount) return
    setDemoPending(true)
    try {
      await signIn(demoAccount.username, demoAccount.password)
    } finally {
      setDemoPending(false)
    }
  }

  return (
    <form className="space-y-5" onSubmit={handleSubmit(onSubmit)} noValidate>
      <div className="mb-2">
        <h1 className="mb-2 text-title-sm font-semibold text-gray-700">Sign in</h1>
        <p className="text-sm text-gray-500">Enter your username and password to sign in.</p>
      </div>
      {formError ? (
        <p className="alert alert-danger text-sm" role="alert">
          {formError}
        </p>
      ) : null}
      <Input label="Username" autoComplete="username" error={errors.username?.message} {...register("username")} />
      <Input
        label="Password"
        type="password"
        autoComplete="current-password"
        error={errors.password?.message}
        {...register("password")}
      />
      <Button className="w-full" type="submit" disabled={isSubmitting || demoPending}>
        {isSubmitting ? "Signing in…" : "Sign in"}
      </Button>
      {demoAccount ? (
        <div className="space-y-3 border-t border-gray-200 pt-5">
          <p className="text-sm text-gray-500">
            Just looking around? Use the read-only demo account (username{" "}
            <span className="font-medium text-gray-700">{demoAccount.username}</span>, password{" "}
            <span className="font-medium text-gray-700">{demoAccount.password}</span>).
          </p>
          <Button className="w-full" type="button" variant="ghost" onClick={onDemo} disabled={isSubmitting || demoPending}>
            {demoPending ? "Signing in…" : "Try the demo"}
          </Button>
        </div>
      ) : null}
    </form>
  )
}
