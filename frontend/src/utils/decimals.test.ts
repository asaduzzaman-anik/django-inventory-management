import { describe, expect, it } from "vitest"

import { isMoney, isQuantity } from "./decimals.ts"

describe("decimal places", () => {
  it("allows up to 3 places for quantities, signed", () => {
    expect(isQuantity("1.234")).toBe(true)
    expect(isQuantity("-2")).toBe(true)
    expect(isQuantity("1.2345")).toBe(false)
    expect(isQuantity("abc")).toBe(false)
  })

  it("allows up to 2 places for money, never negative", () => {
    expect(isMoney("9.99")).toBe(true)
    expect(isMoney("9.999")).toBe(false)
    expect(isMoney("-1")).toBe(false)
  })
})
