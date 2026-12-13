// Match the API's decimal fields: quantities have 3 decimal places, money has 2.
const QUANTITY = /^-?\d+(\.\d{1,3})?$/
const MONEY = /^\d+(\.\d{1,2})?$/

export function isQuantity(value: string) {
  return QUANTITY.test(value.trim())
}

export function isMoney(value: string) {
  return MONEY.test(value.trim())
}

export const QUANTITY_MESSAGE = "Use at most 3 decimal places."
export const MONEY_MESSAGE = "Use at most 2 decimal places."
