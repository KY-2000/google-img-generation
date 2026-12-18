# AGENTS.md — Repository Production Rules (`KY-2000/google-img-generation`)

> **MANDATORY FOR ALL AI AGENTS & AUTOMATED PLANNERS**
> Read this file before creating, editing, remixing, or auditing any JSON production queue under `queues/incoming/`.

---

## 1. Hard Red Line #1 — STRICTLY 2D ASSETS ONLY (No Photorealism, No Photos, No 3D)

The repository owner **strictly rejects photorealistic photography, candid/documentary real-world photos, tabletop/macro studio photos, and 3D renders**. Every newly generated image asset MUST be unmistakably **2D graphic / illustration artwork**.

### Allowed 2D Visual Mediums
- **Designer 4-Icon Sets (primary focus)**:
  - Modern Two-Tone Duotone 2D Vector
  - Clean 2D Flat Geometric Vector
  - Precision 2D Monoline Vector with Offset Spot-Tint Fill
- **2D Commercial Illustrations & Surface Design**:
  - Matte 2D Editorial Gouache Illustration
  - Translucent 2D Botanical / Food Watercolor Illustration
  - 2D Linocut / Woodblock / Risograph Spot-Ink Print Illustration
  - Flat 2D Seamless Repeating Surface Patterns & Ditsy Prints
  - Clean 2D Isolated Clipart / Sticker Graphic Elements on solid pure white background
  - Flat 2D Storybook / Folk-Art / Midcentury Geometric Illustration

### Strictly Forbidden Styles & Subjects (NEVER generate these)
- **Zero photography / photorealism**: No candid/documentary scenes (no real-world outdoor ditches/culverts/lichen/plants, workshop benches/tools/springs/hardware, kitchen counters/towels/appliances, or real plated food photography).
- **Zero studio/macro/product photography**: No tabletop macro photos, no product podiums/plinths/pedestals, no stone/marble/travertine/concrete/anodized-metal/frosted-glass/silk/wax-seal/food-crust macro texture photography, no windowpane shadow photography.
- **Zero 3D styles**: No 3D renders, soft 3D, claymation, needle-felted wool/plush 3D, vinyl blind-box 3D, knitted crochet 3D, tilt-shift miniature dioramas, or photographed physical 3D shadowboxes.
- **Zero camera/photo terminology in positive prompts**: Never write `photograph`, `photography`, `photorealistic`, `photographic`, `DSLR`, `35mm`, `50mm`, `85mm`, `camera lens`, `bokeh`, `depth of field`, `macro photo`, `studio shot`, `documentary photo`, `overhead photo`, `flat lay photography`, or `real-life`.
- **Mandatory explicit 2D medium declaration**: Every positive `prompt` MUST explicitly name its 2D illustration/vector medium (never leave the art medium unspecified, or diffusion models will default to realistic photography).
- **Batch Manager Tab 1 Planner (`config/visual_styles.json`)**: Only use styles in `category = "illustration_2d"`. Never select `photo_cinema`, `tactile_3d`, `luxury_abstract`, or `mix_variety`.

---

## 2. Hard Red Line #2 — STRICT ZERO-TEXT & ANTI-PINK-ELEPHANT PROMPT HYGIENE

Images must contain **ZERO readable text, letters, numbers, words, symbols, or faux typography**.

### Why This Requires Special Care in This Repo
In `stock_pipeline/prompt_builder.py`, `render_image_prompt()` concatenates `"\n\nNegative prompt:\n" + negative` directly into the **single prompt string** passed to `gflow` and local MiniMax H3 (`--cfg-scale 1.0`, no separate negative channel). Mentioning concrete text words or layout slots anywhere in `prompt` or `negative_prompt` triggers the **"pink elephant" effect**, causing the image model to render text.

### Mandatory Prompt Rules
1. **Ban layout-bait & copy-slot phrasing in positive `prompt`**:
   - Never describe the output as a `poster`, `flyer`, `menu`, `brochure`, `checklist`, `price list`, `newsletter cover`, `infographic`, `chart`, `calendar`, `greeting card with text`, `signage`, `price tag`, `receipt`, `newspaper`, `UI screen`, or `website mockup`.
   - Never use phrases like `headline field`, `title field`, `copy field`, `copy space for text`, `caption area`, `label zone`, `text box`, or `space for typography`. Instead, describe purely visual quiet area (e.g., `open uninterrupted solid ivory background across the right half`).
2. **Ban standalone letters, acronyms, numbers, and currency symbols in positive `prompt`**:
   - Never include acronyms (`AI`, `UI`, `UX`, `QR`, `EV`, `ESG`, `VPN`, `ATM`, `API`, `PDF`, `USB`, `HVAC`, `3D`, `35mm`), years (`2026`, `2027`), prices, percentages, or currency glyphs (`$`, `€`, `£`, `¥`, `%`). Describe the purely pictorial silhouette instead (e.g., `sparkling neural node glyph` instead of `AI badge`; `analog roll film canister` instead of `35mm film`).
   - Do not use uppercase section headers like `TOP LEFT:` / `BOTTOM RIGHT:` inside freeform `commercial_background` prompts; describe quadrant positions in natural prose.
3. **Keep `negative_prompt` strictly structural**:
   - Never include concrete fake text examples, sample headings, or brand names inside `negative_prompt` (no `"SALE"`, `"OPEN"`, `"Lorem Ipsum"`, etc.).
   - Use clean structural exclusions only, e.g.: `text, letters, numbers, typography, words, labels, captions, logos, watermarks, photorealism, photography, realistic photo, 3D render, drop shadows, gradients, divider lines, boxes, frames`.
4. **Ban text-heavy physical props**:
   - Avoid billboards, street signs, labeled jars/bottles, open newspapers, printed book pages, receipts, chalkboards, whiteboards, calendars, or monitors displaying code/UI text.

---

## 3. Designer 4-Icon-Per-Image Queue Standard (`agy_icon_set_crawler_*.json`)

When generating designer-ready 4-icon queues:
- **Filename**: `queues/incoming/agy_icon_set_crawler_<YYYYMMDD>_r<HHMMSS>.json`
- **Queue metadata**: `run_id: "TF_AGY_ICON_SET_CRAWLER_<YYYYMMDD>_r<HHMMSS>"`, ISO 8601 `generated_at` with timezone offset (`+08:00`).
- **Asset contract (Route A)**:
  - `asset_type: "commercial_background"`
  - `aspect_ratio: "1:1"`, `resolution: "4K"`, `remove_background: false`, `status: "APPROVED"`
  - **Omit `asset_id`** in source JSON (Batch Manager allocates IDs automatically via `stock_pipeline.queue_ids.prepare_queue_asset_ids`).
  - Include structured `research` fields: `icons` (list of 4 pure-pictorial concepts), `icons_per_image: 4`, `icon_grid: "2x2"`, `content_style: "icon_set"`, `style_family`, `buyer_persona`, `buyer_use_case`, `trend_signal`, `differentiation_reason`, `metadata_seed_keywords`.
- **Visual specification**:
  - Pure solid white background, invisible balanced 2x2 four-quadrant layout with generous clean margins around each icon for effortless designer cutout / SVG auto-tracing.
  - Zero grid lines, zero boxes/cards/frames, zero drop shadows, zero gradients, zero background scenery, zero text.
  - Balanced 1/3 split across **Modern Two-Tone Duotone Vector**, **Clean 2D Flat Geometric Vector**, and **Precision Monoline with Offset Spot-Tint Fill** (e.g., 12 / 12 / 12 for a 36-set / 144-icon batch across 9 disjoint commercial verticals).

---

## 4. Research Compliance, Deduplication & Validation Gates

Before committing or pushing any new queue JSON to `main`:
1. **Sync & Deduplicate**: Run `git fetch origin` first and check ALL historical JSONs under `queues/incoming/` and `queues/production/` for `0` exact theme collisions and `0` high Jaccard similarity overlaps (`>= 0.40`).
2. **Compliance**: Never bypass anti-bot protections, CAPTCHAs, or Adobe Stock DataDome `403` responses. Use public search & visual preview inspection of public thumbnails when researching market demand.
3. **Programmatic Audit Gate (must pass 100%)**:
   - `stock_pipeline.contracts.validate_topic_queue()` passes (tested with temporary `AST` IDs).
   - `stock_pipeline.queue_ids.prepare_queue_asset_ids()` succeeds in an isolated temp directory.
   - `stock_pipeline.batch_manager.discover()` reports `error=None` and `duplicate=False`.
   - Regex gate confirms: `100%` explicit 2D medium, `0` photorealism/3D terms, `0` layout-bait words, `0` standalone acronyms/digits/currency symbols (other than format specs like `1:1`, `4K`, `2x2`), `0` text-example words in `negative_prompt`.
4. **Git Delivery**: Commit only intended repository files (never scratch scripts or `.gitignore` changes), push to `origin/main`, and verify remote GitHub file SHA-256 read-back matches local SHA-256 (`MATCH`).
