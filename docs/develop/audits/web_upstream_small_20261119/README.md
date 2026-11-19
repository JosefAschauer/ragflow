
## RC-204 — the Switch's own id loses its label (branch `lab/rc204-switch-label`)

Facts (read 2026-11-19):
- Upstream `ac4ae3dd4` (#18945) makes `ui/switch.tsx` always render `id={useId()}`, so a `FormLabel htmlFor` no longer
  toggles it (the purpose). Side effects: inside a form the switch has no accessible name; outside a form a caller's
  own `id` is dropped too, so `<Switch id><Label htmlFor>` pairs (e.g. `jsonjoy-builder` `boolean-editor`,
  `array-editor`) neither name nor toggle it.
- `<Switch` appears in 110 places; `FormControl` passes `id={formItemId}` through Radix Slot.

Change:
- `ui/form.tsx`: `useFormItemLabelId()` (the label id inside a `FormItem`, else undefined); `FormLabel` carries it.
- `ui/switch.tsx`: inside a `FormItem` it keeps its own id (no label toggling) and is named by the form label through
  `aria-labelledby`, unless the caller passed `aria-label` or `aria-labelledby`; outside a `FormItem` it keeps the
  caller's `id` (falls back to its own).

Pins: `ui/__tests__/switch.test.tsx` (outside a form: the caller id names and toggles; no id still gets one; inside a
form: named by the label, not toggled; a caller `aria-label` wins) and `switch-fom-field.test.tsx` (named by its label).
Mutants 5/5 killed. Full web Jest 219/219 suites, 1637/1637 tests (this branch alone).
