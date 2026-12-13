import { memo, useCallback, useLayoutEffect, useMemo, useRef, type ReactNode } from "react"

import { Button } from "../../components/ui/Button.tsx"
import { Input } from "../../components/ui/Input.tsx"
import { Select } from "../../components/ui/Select.tsx"
import type { Product } from "../catalog/types.ts"
import { useAvailableStock } from "../inventory/useAvailableStock.ts"
import { emptyLine, type LineDraft } from "./lines.ts"

export function LineEditor({
  lines,
  products,
  warehouseId,
  priceLabel,
  priceKey,
  showAvailable,
  onChange,
}: {
  lines: LineDraft[]
  products: Product[]
  warehouseId: string
  priceLabel: string
  priceKey: "cost_price" | "selling_price"
  showAvailable?: boolean
  onChange: (lines: LineDraft[]) => void
}) {
  // Latest props for the stable callbacks below, so unchanged rows skip re-rendering.
  const latest = useRef({ lines, onChange })
  useLayoutEffect(() => {
    latest.current = { lines, onChange }
  })

  const updateLine = useCallback((key: string, patch: Partial<LineDraft>) => {
    const { lines: current, onChange: emit } = latest.current
    emit(current.map((line) => (line.key === key ? { ...line, ...patch } : line)))
  }, [])

  const removeLine = useCallback((key: string) => {
    const { lines: current, onChange: emit } = latest.current
    emit(current.filter((line) => line.key !== key))
  }, [])

  // Built once per product list and shared by every row's Select.
  const productOptions = useMemo(
    () => [
      <option key="" value="">
        Choose a product
      </option>,
      ...products.map((product) => (
        <option key={product.id} value={product.id}>
          {product.sku} {product.name}
        </option>
      )),
    ],
    [products],
  )

  return (
    <div className="space-y-3">
      {lines.map((line) => (
        <LineRow
          key={line.key}
          line={line}
          products={products}
          productOptions={productOptions}
          warehouseId={warehouseId}
          priceLabel={priceLabel}
          priceKey={priceKey}
          showAvailable={showAvailable}
          removable={lines.length > 1}
          onUpdate={updateLine}
          onRemove={removeLine}
        />
      ))}
      <Button type="button" variant="ghost" onClick={() => onChange([...lines, emptyLine()])}>
        Add line
      </Button>
    </div>
  )
}

const LineRow = memo(function LineRow({
  line,
  products,
  productOptions,
  warehouseId,
  priceLabel,
  priceKey,
  showAvailable,
  removable,
  onUpdate,
  onRemove,
}: {
  line: LineDraft
  products: Product[]
  productOptions: ReactNode
  warehouseId: string
  priceLabel: string
  priceKey: "cost_price" | "selling_price"
  showAvailable?: boolean
  removable: boolean
  onUpdate: (key: string, patch: Partial<LineDraft>) => void
  onRemove: (key: string) => void
}) {
  return (
    <div className="grid gap-3 rounded-lg border border-gray-200 bg-white shadow-theme-xs p-3 sm:grid-cols-2">
      <Select
        label="Product"
        searchable
        searchPlaceholder="Search by SKU or name"
        value={line.product}
        onChange={(event) => {
          const productId = event.target.value
          const product = products.find((item) => String(item.id) === productId)
          onUpdate(line.key, {
            product: productId,
            price: line.price || (product ? product[priceKey] : ""),
          })
        }}
      >
        {productOptions}
      </Select>
      <Input label="Quantity" value={line.quantity} onChange={(event) => onUpdate(line.key, { quantity: event.target.value })} />
      <Input label={priceLabel} value={line.price} onChange={(event) => onUpdate(line.key, { price: event.target.value })} />
      {showAvailable ? <Available warehouseId={warehouseId} productId={line.product} quantity={line.quantity} /> : <div />}
      {removable ? (
        <Button type="button" variant="ghost" onClick={() => onRemove(line.key)}>
          Remove line
        </Button>
      ) : null}
    </div>
  )
})

function Available({ warehouseId, productId, quantity }: { warehouseId: string; productId: string; quantity: string }) {
  const available = useAvailableStock(warehouseId, productId)
  const short = available !== "—" && available !== "Loading…" && available !== "Unavailable" && Number(quantity) > Number(available)
  return (
    <p className={`self-end text-sm ${short ? "text-error-600" : "text-gray-500"}`}>
      Available: {available}
      {short ? ". More than available." : ""}
    </p>
  )
}
