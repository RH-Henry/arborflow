---
name: blender-topology
description: Retopologize, eliminate n-gons, optimize edge flow, and enforce triangle budgets
---

# Blender Topology Skill

## Checklist
- Eliminate all n-gons and non-manifold geometry.
- Ensure clean quad edge loops around bevels, creases, and deformation zones.
- Recalculate normals outside (`Shift+N`) and verify no duplicate vertices (`Merge by Distance`).
- Stay within the requested `max_polys` triangle budget.

## Output
Return the topology audit (quad/tri/n-gon counts, polycount, and fixes applied).
