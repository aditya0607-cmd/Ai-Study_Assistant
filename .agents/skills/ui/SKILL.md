---
name: ui
description: Describe what this skill does and when to use it. Include keywords that help agents identify relevant tasks.
---

<!-- Tip: Use /create-skill in chat to generate content with agent assistance -->

---
name: modern-ui
description: Use when building or restyling any React page or component in the study assistant (dashboard, library, study chat, quiz, viva) so the UI is modern, consistent and accessible.
---

# Modern UI for the study assistant

## Before coding
- Read the existing components and reuse them. Do not create a second version of a button, card or input.
- Stack: React, TypeScript, Tailwind CSS, shadcn/ui, lucide-react icons, Recharts. Check `package.json` and the Tailwind version before adding anything.

## Design tokens
- Define colors as CSS variables with light and dark values. No hex codes in components.
- Neutral background and surfaces, one accent color (indigo), plus success, warning and danger.
- Spacing on a 4px scale. One radius for controls (8px) and one for cards (12px).
- One sans font (Inter or system). Body 15-16px, reading width about 70 characters.
- Borders before shadows. No decorative gradients, glassmorphism or emoji as icons.

## Layout
- Collapsible sidebar on desktop, drawer on mobile. Page header with title and one primary action.
- Dashboard: stat cards, then score trend, then weak topics and recent activity.
- Study: document list beside the chat; input pinned to the bottom; citations as small chips.
- Quiz and viva: one question at a time, centered, with a progress bar.

## Every screen needs
- Loading (skeletons), empty (explain what to do next), error (with retry) and success states.
- Streaming answers that do not jump the scroll when the user has scrolled up.
- Upload with drag and drop, per-file progress and status.

## Accessibility and motion
- Keyboard reachable, visible focus, labelled inputs, contrast at least 4.5:1.
- Never signal right or wrong by color alone; add an icon and text.
- Transitions of 150-200ms; respect `prefers-reduced-motion`.

## Before finishing
Check at 375px, 768px and 1440px in light and dark mode. Run the type check and build. Report anything you could not verify.