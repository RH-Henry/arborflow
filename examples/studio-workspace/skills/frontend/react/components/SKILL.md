---
name: react-components
description: Build accessible, responsive React components with design tokens and clean state boundaries
---

# React Components Skill

## Guidelines
1. Keep components small, composable, and driven by typed props; lift state only when shared by siblings.
2. Follow WCAG 2.1 AA: semantic HTML (`button`, `nav`, `main`), keyboard focus rings, `aria-label` on icon-only controls, and >= 4.5:1 contrast.
3. Handle all 4 UI states explicitly: loading skeleton, empty state, error state with retry, and populated state.
4. Avoid unnecessary `useEffect` chains; prefer derived state during render and server-state hooks for fetching.
5. Use design tokens for spacing, typography, and colors — never scatter arbitrary hex literals.
