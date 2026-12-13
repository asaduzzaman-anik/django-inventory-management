import { describe, expect, it } from "vitest"

import { documentError } from "./apiError.ts"

describe("document errors", () => {
  it("shows a 409 business-rule detail", () => {
    const error = {
      response: {
        data: {
          code: "business_rule",
          detail: "Insufficient available stock for P13BOLT.",
          errors: {},
        },
      },
    }
    expect(documentError(error)).toBe("Insufficient available stock for P13BOLT.")
  })

  it("shows a line validation message", () => {
    const error = {
      response: {
        data: {
          detail: "Validation failed.",
          errors: { items: ["P13BOLT is inactive."] },
        },
      },
    }
    expect(documentError(error)).toBe("P13BOLT is inactive.")
  })

  it("shows field and nested line errors that no input displays", () => {
    const error = {
      response: {
        data: {
          code: "validation_error",
          detail: "Validation failed.",
          errors: {
            customer_email: ["Enter a valid email address."],
            items: [{}, { quantity: ["Ensure that there are no more than 3 decimal places."] }],
          },
        },
      },
    }
    expect(documentError(error)).toBe(
      "Customer email: Enter a valid email address. Line 2 quantity: Ensure that there are no more than 3 decimal places.",
    )
  })
})
