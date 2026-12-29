# NEX UI conventions

- Use a floating popover for help or explanatory information opened by an info button or question mark. Opening it should keep surrounding content in place.
- Reuse the shared `info-trigger` and `info-popover` patterns. Give the popover an accessible heading and a visible × button with an accessible close label. Use native `popover` and `popovertarget` so Escape and clicking outside dismiss it.
