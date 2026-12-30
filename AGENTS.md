# NEX workspace

## Git workflow

- Use `beta-nex` for changes made in this workspace.
- Push only when the user requests it. A request to push uses `origin/beta-nex` by default. Push to `origin/main` only when the user explicitly names `main` as the destination.
- Start commit subjects with `{v1.0}` followed by a short heading.

## UI conventions

- Use a floating popover for help or explanatory information opened by an info button or question mark. Opening it should keep surrounding content in place.
- Reuse the shared `info-trigger` and `info-popover` patterns. Give the popover an accessible heading and a visible × button with an accessible close label. Use native `popover` and `popovertarget` so Escape and clicking outside dismiss it.
- Anchor help popovers to their trigger. Flip above the trigger when needed and keep the panel within the viewport.
- Start tabs with the compact `deck-toolbar` used on Market Overview. Keep explanatory copy in help popovers and primary actions in the header or relevant panel.
- Put filters directly under data-table headings using `data-column-filters` or `addTableFilters`. Omit filters for action-only columns. Keep display filters separate from server-side screening controls and calculations.
