# AGENTS.md — Repository Production Rules (`KY-2000/google-img-generation`)

> **MANDATORY FOR ALL AI AGENTS & AUTOMATED PLANNERS**
> Read this file before creating, editing, remixing, or auditing any JSON production queue under `queues/incoming/`.

---

## Architecture guide for coding agents

Start with the [system map](docs/architecture/README.md) for orientation, or open the page for your task directly.

- Research, styles, Finder or queue contracts → [Planning and queues](docs/architecture/planning-and-queues.md)
- Image models, prompts, QC or metadata → [Image production](docs/architecture/image-production.md)
- AST IDs, cross-device claims, SQLite or recovery → [State and recovery](docs/architecture/state-and-recovery.md)
- Desktop jobs, workers or schedules → [Desktop and scheduling](docs/architecture/desktop-and-scheduling.md)
- Adobe drafts, Dreamstime or rejections → [Marketplace delivery](docs/architecture/marketplace-delivery.md)
- Video queues, media binding or technical checks → [Video production](docs/architecture/video-production.md)
- XHS downloads, wallpapers or standalone CLI → [XHS and standalone tools](docs/architecture/xhs-and-standalone.md)
- Quotas, costs or stock performance → [Usage and performance](docs/architecture/usage-and-performance.md)

Follow the page’s source and test links for implementation details. Query the existing Graphify graph for specific cross-module calls. Update the relevant page when an entry point, data contract or state flow changes.

---


## 1. Hard Red Line #1 — STYLIZED NON-PHOTOREALISTIC ART ONLY (2D + Stylized 2.5D/3D Cartoon Allowed; Zero Real-World Photography)

The repository owner **strictly rejects photorealistic photography, candid/documentary real-world photos, tabletop/macro studio photos, and hyperrealistic renders**. Every newly generated image asset MUST be unmistakably **stylized 2D graphic/illustration artwork OR stylized 2.5D / 3D cartoon, craft, or painterly artwork**.

### Allowed Stylized Visual Mediums
- **Designer 4-Icon Sets (primary focus)**:
  - **2D Vector Icons**: Modern Two-Tone Duotone 2D Vector, Clean 2D Flat Geometric Vector, Precision 2D Monoline Vector with Offset Spot-Tint Fill
  - **Stylized 2.5D / 3D Cartoon Icons** (when requested or rotated): Soft 3D Claymation / Claymorphism Icons, Stylized Isometric 2.5D / 3D Graphic Icons, Matte Vinyl Cute Toy 3D Icons
- **2D Commercial Illustrations & Surface Design**:
  - Matte 2D Editorial Gouache Illustration
  - Translucent 2D Botanical / Food Watercolor Illustration
  - 2D Linocut / Woodblock / Risograph Spot-Ink Print Illustration
  - Flat 2D Seamless Repeating Surface Patterns & Ditsy Prints
  - Clean 2D Isolated Clipart / Sticker Graphic Elements on solid pure white background
  - Flat 2D Storybook / Cel-Shaded / Folk-Art / Midcentury Geometric Illustration
- **Stylized 2.5D & 3D Cartoon / Craft / Painterly Art**:
  - Soft 3D Claymation / Polymer Clay / Claymorphism Cartoon Illustration
  - Cute Needle-Felted Wool / Handmade Plush 3D Cartoon Craft
  - Matte Vinyl Collectible / Blind-Box Stylized 3D Cartoon Figurines
  - Knitted Yarn / Amigurumi Crochet 3D Cartoon Miniatures
  - Stylized Isometric 2.5D / 3D Graphic Scenes & Layered Paper-Cut Illustrations
  - Hand-Painted / Painterly / Cel-Shaded Cartoon & Storybook Illustrations

### Strictly Forbidden Styles & Subjects (NEVER generate these)
- **Zero photography / photorealism**: No candid/documentary real-world scenes (no real outdoor ditches/culverts/lichen/plants, workshop benches/tools/springs/hardware, kitchen counters/towels/appliances, real plated food photography, or realistic human lifestyle/portrait photography).
- **Zero studio/macro/product photography**: No tabletop macro photos, no photorealistic product podiums/plinths/pedestals, no realistic stone/marble/travertine/concrete/anodized-metal/frosted-glass/silk/wax-seal/food-crust macro texture photography, no architectural windowpane shadow photography.
- **Zero hyperrealistic / photorealistic 3D**: Never generate lifelike architectural visualizations, photorealistic product renders, or realistic human CGI. Any 2.5D/3D output MUST stay clearly cartoon, cute craft, clay, matte-vinyl, or stylized graphic illustration.
- **Zero camera/photo terminology in positive prompts**: Never write `photograph`, `photography`, `photorealistic`, `photographic`, `photographed`, `hyperrealistic`, `DSLR`, `35mm`, `50mm`, `85mm`, `camera lens`, `bokeh`, `depth of field`, `macro photo`, `studio shot`, `documentary photo`, `overhead photo`, `flat lay photography`, or `real-life`.
- **Mandatory explicit stylized medium declaration**: Every positive `prompt` MUST explicitly name its 2D illustration/vector OR stylized 2.5D/3D cartoon/craft/painterly medium (never leave the art medium unspecified, or diffusion models will default to realistic camera photography).
- **Batch Manager Tab 1 Planner (`config/visual_styles.json`)**: Allowed categories are `illustration_2d` AND stylized craft/cartoon entries in `tactile_3d` (`claymation_3d`, `wool_felt_plush`, `vinyl_blindbox_3d`, `papercut_diorama`, `knitted_crochet_3d`; keep non-photographic). NEVER select `photo_cinema` (`cinematic_natural_film`, `macro_tabletop_studio`, `scandi_airy_lifestyle`), photorealistic `luxury_abstract` / `commercial_tech`, or `mix_variety` (which mixes in `photo_cinema`).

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
   - Never include badge/UI acronyms (`AI`, `UI`, `UX`, `QR`, `EV`, `ESG`, `VPN`, `ATM`, `API`, `PDF`, `USB`, `HVAC`, `35mm`), years (`2025`, `2026`, `2027`, `2028`), prices, percentages, or currency glyphs (`$`, `€`, `£`, `¥`, `%`). Describe the purely pictorial silhouette instead (e.g., `sparkling neural node glyph` instead of `AI badge`; `analog roll film canister` instead of `35mm film`). Medium specs like `2D`, `2.5D`, `3D cartoon`, `1:1`, `4K`, `2x2` are permitted.
   - Do not use uppercase section headers like `TOP LEFT:` / `BOTTOM RIGHT:` inside freeform `commercial_background` prompts; describe quadrant positions in natural prose.
3. **Keep `negative_prompt` strictly structural**:
   - Never include concrete fake text examples, sample headings, or brand names inside `negative_prompt` (no `"SALE"`, `"OPEN"`, `"Lorem Ipsum"`, etc.).
   - Use clean structural exclusions only:
     - For flat 2D vector icon sets: `text, letters, numbers, typography, words, labels, captions, logos, watermarks, photorealism, photography, realistic photo, 3D render, drop shadows, gradients, divider lines, boxes, frames`.
     - For stylized 2.5D/3D cartoon/clay/vinyl/painterly assets: `text, letters, numbers, typography, words, labels, captions, logos, watermarks, photorealism, photography, realistic photo, hyperrealistic 3D, camera blur, bokeh, real-life scene`.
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
  - Pure solid white background, invisible balanced 2x2 four-quadrant layout with generous clean margins around each icon for effortless designer cutout / SVG auto-tracing (or isolated PNG stickers for stylized 2.5D/3D cartoon icon packs).
  - Zero grid lines, zero boxes/cards/frames, zero background scenery, zero text.
  - Default 2D vector batches use a balanced 1/3 split across **Modern Two-Tone Duotone Vector**, **Clean 2D Flat Geometric Vector**, and **Precision Monoline with Offset Spot-Tint Fill** (zero drop shadows / zero gradients). Stylized 2.5D/3D cartoon batches may also rotate **Soft 3D Claymorphism**, **Isometric 2.5D Cartoon**, and **Matte Vinyl Cute 3D** on pure solid white backgrounds.

---

## 4. Research Compliance, Deduplication & Validation Gates

Before committing or pushing any new queue JSON to `main`:
1. **Sync & Deduplicate**: Run `git fetch origin` first and check ALL historical JSONs under `queues/incoming/` and `queues/production/` for `0` exact theme collisions and `0` high Jaccard similarity overlaps (`>= 0.40`).
2. **Compliance**: Never bypass anti-bot protections, CAPTCHAs, or Adobe Stock DataDome `403` responses. Use public search & visual preview inspection of public thumbnails when researching market demand.
3. **Programmatic Audit Gate (must pass 100%)**:
   - `stock_pipeline.contracts.validate_topic_queue()` passes (tested with temporary `AST` IDs).
   - `stock_pipeline.queue_ids.prepare_queue_asset_ids()` succeeds in an isolated temp directory.
   - `stock_pipeline.batch_manager.discover()` reports `error=None` and `duplicate=False`.
   - Regex gate confirms: `100%` explicit stylized art medium (2D vector/illustration OR stylized 2.5D/3D cartoon/craft/painterly), `0` photorealism/camera/documentary-photo terms, `0` layout-bait words, `0` banned acronyms/years/currency symbols, `0` text-example words in `negative_prompt`.
4. **Git Delivery**: Commit only intended repository files (never scratch scripts or `.gitignore` changes), push to `origin/main`, and verify remote GitHub file SHA-256 read-back matches local SHA-256 (`MATCH`).
