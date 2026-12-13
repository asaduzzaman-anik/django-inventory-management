import type { FieldValues, Path, UseFormSetError } from "react-hook-form"

import type { ApiErrorBody } from "../types/api.ts"

export function apiDetail(error: unknown) {
  const body = (error as { response?: { data?: ApiErrorBody } }).response?.data
  return body?.detail ?? "Request failed."
}

export function applyFieldErrors<T extends FieldValues>(error: unknown, setError: UseFormSetError<T>) {
  const errors = (error as { response?: { data?: ApiErrorBody } }).response?.data?.errors
  if (!errors) {
    return
  }
  for (const [key, value] of Object.entries(errors)) {
    if (key === "non_field_errors") {
      continue
    }
    const message = Array.isArray(value) ? value.join(" ") : String(value)
    setError(key as Path<T>, { message })
  }
}

export function formBanner(error: unknown) {
  const body = (error as { response?: { data?: ApiErrorBody } }).response?.data
  const nonField = body?.errors?.non_field_errors
  if (nonField) {
    return Array.isArray(nonField) ? nonField.join(" ") : String(nonField)
  }
  if (body?.detail && body.detail !== "Validation failed.") {
    return body.detail
  }
  return ""
}

function fieldLabel(key: string) {
  const text = key.replace(/_/g, " ")
  return text.charAt(0).toUpperCase() + text.slice(1)
}

// Flattens DRF errors into readable sentences, including nested line errors such as
// {items: [{}, {quantity: ["..."]}]} which become "Line 2 quantity: ...".
export function errorMessages(errors: unknown, prefix = ""): string[] {
  if (errors === null || errors === undefined || errors === "") return []
  if (typeof errors === "string") return [prefix ? `${prefix}: ${errors}` : errors]
  if (Array.isArray(errors)) {
    if (errors.every((item) => typeof item === "string")) {
      const text = errors.join(" ")
      return text ? [prefix ? `${prefix}: ${text}` : text] : []
    }
    return errors.flatMap((item, index) => {
      if (typeof item === "string") return errorMessages(item, prefix)
      const line = `Line ${index + 1}`
      return errorMessages(item, prefix ? `${prefix} ${line.toLowerCase()}` : line)
    })
  }
  if (typeof errors === "object") {
    return Object.entries(errors as Record<string, unknown>).flatMap(([key, value]) => {
      // Document-level and line messages read better without a field label.
      if (key === "non_field_errors" || key === "items") return errorMessages(value, prefix)
      const label = prefix ? `${prefix} ${key.replace(/_/g, " ")}` : fieldLabel(key)
      return errorMessages(value, label)
    })
  }
  return [String(errors)]
}

// For document forms whose line fields are not bound to inputs: show every error in the banner.
export function documentError(error: unknown) {
  const body = (error as { response?: { data?: ApiErrorBody } }).response?.data
  const messages = errorMessages(body?.errors)
  if (messages.length) {
    return messages.join(" ")
  }
  return formBanner(error)
}
