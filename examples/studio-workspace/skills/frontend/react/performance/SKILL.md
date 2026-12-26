---
name: react-performance
description: Profile and eliminate unnecessary re-renders, bundle bloat, and layout shifts in React apps
---

# React Performance Skill

## Guidelines
1. Measure before optimizing: inspect React DevTools Profiler flamegraphs and bundle analyzer treemaps.
2. Code-split heavy routes and charting/3D libraries via `React.lazy` and dynamic `import()`.
3. Prevent Cumulative Layout Shift (CLS) by specifying explicit image dimensions and skeleton heights.
4. Virtualize lists over 100 items and debounce expensive filter inputs.
5. Audit third-party dependencies for tree-shaking and replace bloated moment/lodash full imports.
