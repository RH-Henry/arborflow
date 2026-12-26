---
name: blender-rendering
description: Configure Cycles/EEVEE render settings, denoising, passes, and output compositing
---

# Blender Rendering Skill

## Guidelines
- Configure `Cycles` (GPU) with adaptive sampling, OpenImageDenoise, and AgX view transform.
- Set output resolution, color depth (16-bit PNG or OpenEXR), and Cryptomatte/Mist passes when needed.
- Render a quick low-sample test pass before committing to full 4K production samples.

## Output
Return the exact render configuration and output file paths.
