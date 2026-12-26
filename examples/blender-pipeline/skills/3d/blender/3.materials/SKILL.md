---
name: blender-materials
description: Build physically based Principled BSDF materials, UV layouts, and procedural wear
---

# Blender Materials Skill

## Guidelines
- Unwrap UVs with consistent texel density and zero overlapping islands (except intentional mirrors).
- Use `Principled BSDF` with physically plausible roughness and metallic maps.
- Prefix all materials with `MAT_` and pack external textures only when requested.

## Output
Return the shader node setup summary and texture slot map.
