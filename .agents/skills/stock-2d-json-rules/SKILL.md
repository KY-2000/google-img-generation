---
name: stock-2d-json-rules
description: Hard production rules for generating, remixing, or auditing Adobe Stock / Dreamstime image JSON queues in KY-2000/google-img-generation. Enforces stylized non-photorealistic art (2D vector/illustration/icon sets AND stylized 2.5D/3D cartoon, claymation, vinyl, plush, isometric, painterly art allowed; ZERO photorealism, ZERO real-world documentary/macro photography), strict zero-text anti-pink-elephant prompt hygiene, designer 4-icon-per-image specifications, Skill-managed Trends keyword packs, full-repo deduplication, compliance, and GitHub SHA-256 verification. MUST be looked up and followed whenever the user asks to generate JSON queues, crawl stock topics, run remix, or create 4-icon sets.
---

# Stock Stylized JSON Queue Production Rules (`KY-2000/google-img-generation`)

Follow every rule below strictly whenever generating, remixing, or auditing image production queues under `queues/incoming/`.

---

## 1. Hard Red Line #1 — STYLIZED NON-PHOTOREALISTIC ART ONLY (2D + Stylized 2.5D/3D Cartoon Allowed; Zero Real-World Photography)

The user explicitly rejects **photorealistic real-world photography, everyday documentary photos, tabletop/macro studio photos, and hyperrealistic renders**. Every asset MUST be unmistakably **stylized 2D graphic/illustration artwork OR stylized 2.5D / 3D cartoon, craft, or painterly artwork**.

### Allowed Stylized Visual Mediums
- **Designer 4-Icon Sets (preferred primary format)**:
  - **2D Vector Icons**: Modern Two-Tone Duotone 2D Vector, Clean 2D Flat Geometric Vector, Precision 2D Monoline Vector with Offset Spot-Tint Fill
  - **Stylized 2.5D / 3D Cartoon Icons** (when requested or rotated): Soft 3D Claymation / Claymorphism Icons, Stylized Isometric 2.5D / 3D Graphic Icons, Matte Vinyl Cute Toy 3D Icons
- **2D Commercial Illustrations & Surface Design**:
  - Matte 2D Editorial Gouache Illustration
  - Translucent 2D Botanical / Food Watercolor Illustration
  - 2D Linocut / Woodblock / Risograph Spot-Ink Print Illustration
  - Flat 2D Seamless Repeating Patterns & Ditsy Prints
  - Clean 2D Isolated Clipart / Sticker Graphic Elements on solid pure white background
  - Flat 2D Storybook / Cel-Shaded / Folk-Art / Midcentury Geometric Illustration
- **Stylized 2.5D & 3D Cartoon / Craft / Painterly Art**:
  - Soft 3D Claymation / Polymer Clay / Claymorphism Cartoon Illustration
  - Cute Needle-Felted Wool / Handmade Plush 3D Cartoon Craft
  - Matte Vinyl Collectible / Blind-Box Stylized 3D Cartoon Figurines
  - Knitted Yarn / Amigurumi Crochet 3D Cartoon Miniatures
  - Stylized Isometric 2.5D / 3D Graphic Scenes & Layered Paper-Cut Illustrations
  - Hand-Painted / Painterly / Cel-Shaded Cartoon & Storybook Illustrations

### Strictly Forbidden Styles & Vocabulary
- **NEVER generate** real-world documentary/candid scenes (e.g., real outdoor ditches/culverts/lichen/plants, workshop benches/tools/springs/hardware, kitchen counters/towels/appliances, real plated food photos, or realistic human lifestyle/portrait photography).
- **NEVER generate** tabletop macro studio photos, photorealistic product podiums/pedestals/plinths, realistic stone/concrete/metal/glass/fabric/food-crust macro texture photos, or architectural windowpane shadow photos.
- **NEVER generate** hyperrealistic / photorealistic 3D architectural visualizations, realistic product renders, or realistic human CGI. Any 2.5D/3D asset must stay unmistakably cartoon, cute craft, clay, matte-vinyl, or stylized graphic art.
- **NEVER use photo/camera terms in positive prompts**: `photograph`, `photography`, `photorealistic`, `photographic`, `photographed`, `hyperrealistic`, `DSLR`, `35mm`, `50mm`, `85mm`, `camera lens`, `bokeh`, `depth of field`, `macro photo`, `studio shot`, `documentary photo`, `overhead photo`, `flat lay photography`, `real-life`.
- **ALWAYS explicitly declare the stylized art medium** in every positive `prompt` (2D vector/illustration OR stylized 2.5D/3D cartoon/craft/painterly; never omit the medium, or diffusion models default to realistic camera photography).
- When advising on Batch Manager Tab 1 Planner (`config/visual_styles.json`), allow `category = "illustration_2d"` AND stylized cartoon/craft entries in `category = "tactile_3d"` (`claymation_3d`, `wool_felt_plush`, `vinyl_blindbox_3d`, `papercut_diorama`, `knitted_crochet_3d`; keep non-photographic). NEVER select `photo_cinema`, photorealistic `luxury_abstract` / `commercial_tech`, or `mix_variety` (which mixes in `photo_cinema`).

---

## 2. Hard Red Line #2 — STRICT ZERO-TEXT & ANTI-PINK-ELEPHANT PROMPT HYGIENE

Every image must have **ZERO readable text, letters, numbers, acronyms, words, currency glyphs, or fake typography**.

### Technical Root Cause in This Repo
`stock_pipeline/prompt_builder.py` appends `"\n\nNegative prompt:\n" + negative` directly onto the single prompt string sent to `gflow` and local MiniMax H3 (`--cfg-scale 1.0`, no separate `-n` channel). Any concrete text sample or layout-slot noun triggers the **pink-elephant effect** and causes generated text.

### Mandatory Prompt Construction Rules
1. **Ban layout-bait / copy-slot words in positive `prompt`**:
   - Forbidden words inside `prompt`: `poster`, `flyer`, `menu`, `brochure`, `checklist`, `price list`, `newsletter`, `headline`, `title field`, `copy field`, `copy space for text`, `caption`, `infographic`, `chart`, `calendar`, `price tag`, `signage`, `receipt`, `newspaper`, `book page`, `UI screen`, `interface`, `label`, `text box`, `greeting card with text`, `website mockup`.
   - Keep commercial buyer use cases strictly inside `research.buyer_use_case` — NEVER leak them into `prompt`.
   - Describe open areas purely visually (e.g., `clean uninterrupted solid ivory background across the right half`).
2. **Ban standalone acronyms, uppercase abbreviations, digits, and currency symbols in positive `prompt`**:
   - No badge/UI acronyms (`AI`, `UI`, `UX`, `QR`, `EV`, `ESG`, `VPN`, `ATM`, `API`, `PDF`, `USB`, `HVAC`, `35mm`), years (`2025`–`2028`), `$`, `€`, `£`, `¥`, `%`. Medium/format specs like `2D`, `2.5D`, `3D cartoon`, `1:1`, `4K`, `2x2` are permitted.
   - Replace acronym-dependent objects with pure-pictorial icons (e.g., `sparkling neural node emblem`, `analog roll film canister`, `stylized coin stack`).
   - Never include uppercase section headers (`TOP LEFT:`, `BOTTOM RIGHT:`, `SCENE:`) in `commercial_background` prompts; write smooth natural prose.
3. **Keep `negative_prompt` strictly structural**:
   - NEVER list concrete fake text words, sample headlines, or brand names inside `negative_prompt`.
   - For flat 2D vector icon sets: `text, letters, numbers, typography, words, labels, captions, logos, watermarks, photorealism, photography, realistic photo, 3D render, drop shadows, gradients, divider lines, boxes, frames`.
   - For stylized 2.5D/3D cartoon/clay/vinyl/painterly assets: `text, letters, numbers, typography, words, labels, captions, logos, watermarks, photorealism, photography, realistic photo, hyperrealistic 3D, camera blur, bokeh, real-life scene`.
4. **Ban text-heavy objects**:
   - Avoid signs, billboards, labeled bottles/jars, receipts, newspapers, printed pages, calendars, chalkboards, whiteboards, or computer monitors displaying text/code.

---

## 3. Designer 4-Icon-Per-Image Queue Standard

Default format when the user asks for designer 4-icon rounds (`再跑一次` / `4个icon为一张图片`):
- **Path**: `queues/incoming/agy_icon_set_crawler_<YYYYMMDD>_r<HHMMSS>.json`
- **Queue fields**: `run_id: "TF_AGY_ICON_SET_CRAWLER_<YYYYMMDD>_r<HHMMSS>"`, `topic_finder_version`, `generated_at` (ISO 8601 with `+08:00`), `research`, `assets`.
- **Asset fields (Schema Route A)**:
  - `asset_type: "commercial_background"`
  - `aspect_ratio: "1:1"`, `resolution: "4K"`, `remove_background: false`, `status: "APPROVED"`
  - **Omit `asset_id`** (Batch Manager allocates IDs automatically via `prepare_queue_asset_ids`).
  - `research`: include `icons` (4 distinct pure-pictorial concepts), `icons_per_image: 4`, `icon_grid: "2x2"`, `content_style: "icon_set"`, `style_family`, `buyer_persona`, `buyer_use_case`, `trend_signal`, `differentiation_reason`, `visual_reference_urls`, `metadata_seed_keywords`.
- **Visual design**:
  - Pure solid white background, invisible balanced 2x2 four-quadrant grid with generous breathing margins for designer cutout / SVG auto-tracing (or isolated PNG stickers for stylized 2.5D/3D cartoon icon packs).
  - Zero divider lines, boxes, cards, frames, background scenery, or text.
  - Default 2D vector batches use a balanced 1/3 split across **Modern Two-Tone Duotone Vector**, **Clean 2D Flat Geometric Vector**, and **Precision Monoline with Offset Spot-Tint Fill** (default batch size: **36 sets / 144 icons** across **9 disjoint commercial verticals × 4 sets**). Stylized 2.5D/3D cartoon icon batches may also rotate **Soft 3D Claymorphism**, **Isometric 2.5D Cartoon**, and **Matte Vinyl Cute 3D** on pure solid white backgrounds.

---

## 4. Curated Multi-Style Rotation Library (`references/style_catalog.json`)

To avoid repeating the same 3 styles across rounds, always draw from `references/style_catalog.json` (**21 verified non-photorealistic styles** distilled from the Top 3 highest-star open-source visual/prompt Skills on GitHub: `JimLiu/baoyu-skills` 28.5k★, `MengTo/Skills` 10.9k★, and `YouMind-OpenLab/nano-banana-pro-prompts-recommend-skill` 1.95k★):
- **2D Vector Core (3)**: `duotone_2d_vector`, `flat_geometric_2d`, `monoline_spot_tint_2d`
- **2D Expressive Graphic & Print (6)**: `bold_pop_extruded_2d`, `outlined_cartoon_2d`, `halftone_open_line_2d`, `two_colour_riso_brush_2d`, `kawaii_pastel_sticker_2d`, `pixel_art_retro_2d`
- **2D Painterly & Editorial (5)**: `grainy_gouache_2d`, `storybook_watercolor_2d`, `morandi_doodle_journal_2d`, `ink_sketch_wash_2d`, `linocut_folk_print_2d`
- **Stylized 2.5D & 3D Cartoon / Craft (7)**: `claymation_soft_3d`, `isometric_mono_25d`, `isometric_kawaii_diorama_3d`, `papercut_layered_3d`, `origami_faceted_25d`, `needle_felt_plush_3d`, `amigurumi_crochet_3d`

Every entry in `references/style_catalog.json` is pre-audited against `scripts/audit_2d_queue.py` (`--audit-style-catalog`) for zero photorealism and zero text triggers. Rotate across `rotation_groups` when generating new rounds unless the user explicitly locks specific styles.

---

## 5. Unified Skill-Managed Trends Keyword Packs (Zero Python Edits Required Locally)

When running local residential-IP Google Trends discovery via `tools/fetch_google_trends.py`, either use the built-in `--preset icon_sets_stylized` / `--preset stylized_discover_seeds` or pass the Skill-managed keyword seed file (`references/trends_keywords_stylized.txt`) directly:

```powershell
python tools/fetch_google_trends.py --keywords-file <path-to-skill>/references/trends_keywords_stylized.txt --preset none --skip-rss --skip-categories --gprop images --timeframe "today 3-m" --include-related
```

---

## 6. Mandatory Workflow & Verification Checklist

Execute all steps in order before reporting completion:
1. **Sync & Baseline**: `git fetch origin` & ensure `main` is synced; index ALL existing JSONs across `queues/incoming/` and `queues/production/`.
2. **Compliant Research & Visual Inspection**:
   - Never bypass Adobe Stock DataDome `403` or any CAPTCHA/anti-bot gate.
   - Discover fresh commercial niches via `google_search` on public stock catalogs (e.g., Vecteezy), download public preview thumbnails into `<artifact_dir>/scratch/`, stitch into contact sheets, and visually inspect them via `view_file` to verify real market styling and zero overlap.
3. **Zero-Token Dual-Layer Deduplication (Theme + Individual Icon)**:
   - Run `python3 scripts/audit_2d_queue.py --dedup-repo <repo_root> <queue.json>` (`0` AI tokens, pure Python).
   - Verify `0` exact theme collisions, `0` set-theme Jaccard overlaps (`>= 0.40`), `0` duplicate sibling icons within the same 4-icon image, and `0` cross-queue single-icon collisions (`>= 0.65`) against the entire historical repository.
4. **Automated Quality & Contract Gates (must all pass)**:
   - `scripts/audit_2d_queue.py --dedup-repo <repo_root> <queue.json>` exits `0` with `0` violations across explicit stylized 2D/2.5D/3D cartoon medium, zero photorealism/camera/documentary-photo terms, zero layout-bait words, zero banned acronyms/years/currency symbols, zero section headers, and zero single-icon duplicates.
   - `stock_pipeline.contracts.validate_topic_queue()` passes (tested with temporary `AST` IDs).
   - Isolated `stock_pipeline.queue_ids.prepare_queue_asset_ids()` passes.
   - Live `stock_pipeline.batch_manager.discover()` reports `error=None` and `duplicate=False`.
5. **Commit, Push & Verify**:
   - Commit ONLY the target queue JSON (never commit scratch scripts or `.gitignore` changes).
   - Push to `origin/main` and verify remote GitHub content SHA-256 read-back via `gh api` equals local SHA-256 (`MATCH`).
   - Save a concise research record `.md` artifact and a `UserFacing: true` `.url.json` GitHub bookmark card, and avoid re-summarizing the artifact tables in chat.
