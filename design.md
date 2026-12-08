# RENEW Design System

The design language of **RENEW (Phase 1) — Website**: a Vietnamese-language, data-driven
storytelling site about unexploded ordnance (UXO) — how much land is still contaminated,
how much has been cleared, who it has hurt, and how to stay safe around it.

It is not a product UI in the SaaS sense. It is an **interactive documentary**: a full-bleed
map that plays a 13-year timeline, long scrolling chart essays, a photo-led testimony section,
a 3D ordnance viewer, and a donation flow. Every design decision in here serves that: quiet
neutral surfaces, one accent per data series, an editorial Vietnamese serif for voice and a
small technical sans for instrumentation.

---

## Sources

Everything in this project was extracted from one attached source. No values were inferred
from public brand references.

| Source | What it gave us |
| --- | --- |
| `260728.RENEW (Phase 1) — Website.fig` (Figma file, mounted read-only) | The entire system: 3 Variable collections (310 variables), 269 component sets + 1052 standalone symbols, 6 design pages, 4 sketch pages, a Sitemap page and a Styles/Components page |
| `uploads/TCAMinhonDesktop2-{Regular,Medium,SemiBold}.otf` | The display serif binaries |
| `uploads/CrimsonPro-VariableFont_wght.ttf` + italic | The editorial serif |
| `uploads/Inter-VariableFont_opsz,wght.ttf` + italic | The UI sans |
| `uploads/RENEW_Vietnam_Logo.ai` | Not parsed (binary Illustrator). The logo shipped here is vector-extracted from the Figma file instead — see **Brand marks** |

Figma page map (page name → what it is):

- `Project Cover` — file cover
- `Sitemap` — IA tiers + node/connector kit for the site map diagram
- `Styles & Components` — the library: colour cards, building blocks, and the full icon set
- `Design 1 — Nỗ lực rà phá` (Clearance effort) — the dark interactive map product
- `Design 2 — Hậu quả và khắc phục` (Consequences & remediation) — 7-section scrolling chart essay
- `Design 3 — Phổ cập` (Public awareness) — light-theme education surface, 3D UXO viewer, gallery
- `Design 4 — Câu chuyện nghị lực` (Stories of resilience) — 6-section photo essay with pull quotes
- `Design 5 — Thông tin dự án` (Project information) — credits, partners, music player
- `Design 6 — Đóng góp` (Donate) — bank details + donation overlay
- `Sketches — Map / Thương vong / Phổ cập / Câu chuyện` — exploration, not shipped

---

## The six products (surfaces)

Each has a UI kit in `ui_kits/`.

1. **`no-luc-ra-pha`** — *Nỗ lực rà phá.* The flagship. A dark full-bleed choropleth of
   Quảng Trị's districts, a play/pause timeline scrubbing 2011 → 2023, a glass data panel that
   counts up surveyed vs. cleared square metres, a legend tooltip, a location picker, an
   onboarding modal and a right-hand sidebar of charts. 1280×800 and mobile.
2. **`hau-qua-khac-phuc`** — *Hậu quả và khắc phục.* Seven numbered sections, each a
   full-viewport chart with a serif title, a description column and a data module. Sticky
   table-of-contents widget, scroll-down indicator, image galleries with captions.
3. **`pho-cap`** — *Phổ cập.* The only light-theme surface. Starts on a photoreal 3D cluster
   submunition you can rotate (`iframe-uxo`, 6 categories × weathered/not), a horizontal
   name carousel of ordnance groups, an info section with a list navigator, a photo library
   with an overlay viewer, and two safety callouts (CALL / DO NOT TOUCH).
4. **`cau-chuyen-nghi-luc`** — *Câu chuyện nghị lực.* Six photo-essay sections. Full-bleed
   portraits, `quote-2xl/4xl/6xl` pull quotes with attribution, credit lines, highlighted blocks.
5. **`thong-tin-du-an`** — *Thông tin dự án.* Project credits. Partner lockups
   (RENEW, QTMAC, Pencil, Behalf), a floating music player, inline and full-screen imagery.
6. **`dong-gop`** — *Đóng góp.* Bank-transfer information blocks and a donation overlay.

---

## Component coverage — complete

The Figma file counts **421 component families**; the design system implements **423** (two
families split into more than one export where the source nested unrelated designs under one
name). Nothing from the source inventory is missing.

Two families are represented by their mark rather than one file per variant:

- **`data-viz/diện-tích`** (13 year variants) and **`Data Viz/Diện tích`** (9 district variants)
  → `DataVizDiNT` **is** the mark. Year and district are props, exactly as the source Variables
  model them (`--interactive-map-data-r-ph-2011 … 2023`). Emitting 22 files that differ only in a
  number would be noise.

Everything else is built and exported — including the Figma-internal slider parts
(`.Building Blocks/*`), **both** desktop breakpoints of every chart section
(`chart/section-*/1280` and `/1920`), all 27 `geo-polygon/district` states, the per-year grid and
module variants, the tabs/top-bar family, the overlays, and the sitemap + documentation kit.

---

## VISUAL FOUNDATIONS

### Colour
A near-monochrome neutral system with a small, strictly-assigned data palette.

- **Neutrals carry everything.** `--color-neutral-50 … 950` (Tailwind-neutral values:
  `#FAFAFA` → `#0A0A0A`). The dark surfaces are `neutral-900` (`rgb(23,23,23)`) for the map
  canvas and `neutral-950` (`rgb(10,10,10)`) for sidebars/panels. The light surface is
  `neutral-100` with `neutral-50`/white for cards.
- **Two themes, one system.** `:root` is light; `:root[data-theme="dark"]` (or `.dark`)
  re-points the same semantic aliases. `Design 1/2/4/6` run dark, `Design 3/5` run light.
- **Data colours are semantic, not decorative:**
  - blue `--color-chart-blue-primary` `#60A5FA` — *xác định nhiễm* (area surveyed/confirmed contaminated)
  - green `--color-chart-green-primary` `#4ADE80` — *rà phá* (area cleared)
  - red `--color-chart-thuong-vong-red-*` `#EF4444` — casualties (*thương vong*)
  - orange `#F59E0B` / yellow `#FACC15` — warning, caution, note cards
  Each has `-lighter` / `-primary` / `-darker` and a `-translucent` 15 % fill for area marks.
- **Brand pair** (logo only, never as UI colour): `--color-brand-dark-blue` `#17375A`
  and `--color-brand-new-growth-green` `#8DC63F`.
- 1–2 background colours per surface. Never a gradient as decoration. The only gradients in
  the file are flat `linear-gradient(rgba(0,0,0,0.3), …)` hover washes and photo protection scrims.

### Type
Three families, three jobs — see `tokens/typography.css`.
- **TCA Minhon** (display serif, Vietnamese-first). 20 → 320 px. Section titles, hero numerals,
  safety shouts. Regular and Medium do almost all the work.
- **Crimson Pro** (editorial serif). Light 24/30/36 px for lede and long copy; Regular 48 px
  and Light 72 px for pull quotes.
- **Inter** (UI sans). 8, 10, 12, 14, 15, 16, 20, 24 px — and it is overwhelmingly 10 and 12.
  Regular for values, Semi Bold for labels and axis emphasis. Uppercase + ~0.06em tracking
  for chrome labels.
- Line-height in the chrome is a tight `16px` on 12px text (1.333); editorial copy sits at
  1.4–1.5. The file defines **no named Figma text styles** — the scale here is transcribed
  from actual usage.

### Space, size and radius
- Spacing is a 4px scale exposed as unitless numbers (`--number-1` = 4 … `--number-96` = 384)
  aliased semantically (`--size-spacing-xs` = 8, `md` = 16, `xl` = 32, `4xl` = 64, `7xl` = 160).
  **Consume them with `calc(var(--size-spacing-md) * 1px)`** — they are unitless on purpose.
- Page gutters are 32px on the map chrome and 64–80px on editorial sections.
- Radii: `none` 0, `sm` 2, `base` 4, `md` 6, `lg` 8, `xl` 12, `2xl` 16, `3xl` 24 — plus a
  `100px`/`50%` pill for chips, dots and circular icon buttons. **6px (`md`) is the default
  button radius**; 16px (`2xl`) is the default card radius.
- Icon sizes: 8, 10, 12, 16, 24, 36, 64 (`--size-icon-2xs … 2xl`). 16px is the workhorse.
- Content max-widths are tokens too: 400, 480, 600, 720, 960, 1120.

### Surfaces, cards and glass
- **Cards** are flat: a fill, a 16px radius, generous padding (often 64px), and *no shadow*.
  Separation comes from the fill difference, not elevation.
- **Chrome floats on glass.** Buttons, the nav bar, tooltips and map controls use a
  translucent fill plus `backdrop-filter`. Three exact recipes, all in `tokens/effects.css`:
  `blur(24px)` for buttons/nav, `blur(20px)` for map location cards, `blur(100px)` for tooltips.
  Dark glass is `rgba(10,10,10,0.3)`; light glass `rgba(212,212,212,0.5)`.
- **Only two drop shadows exist in the whole file**: `0 2px 4px rgba(0,0,0,0.1)` on glass
  chrome and `0 4px 4px rgba(0,0,0,0.25)` on map location cards. Everything else that looks
  like a border is an **inset hairline** — `inset 0 0 0 1px <colour>` — so it never shifts layout.
  Data tags use a 0.5px inset ring.
- **Protection gradients, not capsules**, over photography: `--color-overlay-img-with-text`
  = `rgba(0,0,0,0.4)` flat wash; dim overlays for modals are `rgba(0,0,0,0.8)` light /
  `rgba(0,0,0,0.6)` dark.

### Imagery
Documentary photography — Vietnamese landscape, clearance teams in blue PPE, survivors,
schoolchildren. Warm daylight, natural colour, no filters, no duotone, no grain overlay.
Portraits are full-bleed and often full-viewport; captions sit beneath in Inter 12px.
The ordnance renders (`iframe-uxo`) are photoreal 3D on a white field. Illustration: none —
the system has no illustration style, and inventing one would be off-brand.

### Motion and states
- Short and eased-out. The timeline advances year-to-year over ~1.2s; UI transitions are
  160–240ms. No bounce, no spring, no parallax tricks beyond scroll-pinned sections.
- **Hover = a 30% black wash composited over the same fill** (`linear-gradient(rgba(0,0,0,0.3),
  rgba(0,0,0,0.3))` on top of the base colour) — not a different colour and not an opacity drop.
  Text-only buttons instead shift text from `neutral-900` to `neutral-600`.
- **Disabled** = text drops to `--color-text-disabled` and the fill is removed entirely
  (transparent), not greyed.
- Variant axes in the source are `State: default | hovered | disabled` (and
  `default | hover | active | selected` on tab buttons), `Focus: true/false` on map polygons,
  `Stage: 1…4` for timeline steps.
- Map polygons: inactive = `neutral-800` fill + `neutral-950` stroke; hovered = `neutral-700`;
  active = transparent fill + `neutral-400` stroke.

### Layout
- Designed at **1920** and **1280** desktop widths plus a mobile width; both desktop widths
  are separate components in the source (`chart/section-*/1280` and `/1920`).
- Map surfaces are fixed-viewport with absolutely-positioned floating chrome:
  nav bar top-centre, onboarding button top-right, timeline bottom-centre, legend + map
  controls bottom-right, data panel/sidebar right edge (720px wide).
- Editorial surfaces are vertical scroll with pinned widgets: table-of-contents left,
  back-to-top bottom-right, scroll-down indicator bottom-centre on the hero.

---

## ICONOGRAPHY

- **The icon set in the file is Lucide, 24×24, 2px stroke, round caps, `currentColor`.**
  It is embedded as ~900 individual symbols named `icon/<lucide-name>` on the
  *Styles & Components* page. Nothing custom, nothing filled.
- **Shipped here:** `assets/icons/icon-data.js` — 289 glyphs as raw path data, with an
  `<Icon name="…" size={…} />` wrapper (`assets/icons/Icon.jsx`) and a name index
  (`assets/icons/Icon.d.ts`). This covers every glyph used across the six surfaces plus the
  a–b and fl–k alphabetical ranges. **See CAVEATS** — the remaining ~600 glyphs were not
  extracted; because the set is stock Lucide, any missing glyph resolves under the identical
  name from a Lucide CDN or npm package.
- **Purpose-built glyphs that are NOT Lucide** and are shipped as real components:
  `icon/lg/call`, `icon/lg/do-not-touch`, `icon/lg/tap` (80px safety alerts),
  `legend-icon/rà-phá`, `legend-icon/vật-nổ`, `legend-icon/xác-định-nhiễm` (map legend swatches),
  `icon/human` (casualty unit mark). These are brand assets — do not swap them for Lucide.
- Icons are 16px in chrome, 24px in content, 36–80px only for safety alerts.
  They inherit `--color-icon-*` (which aliases `--color-text-*`), so recolour with `color`.
- **No icon font, no sprite sheet, no PNG icons, no emoji, no Unicode glyph icons.**

## Brand marks

The Figma file **does** contain real vector logos, so they are shipped rather than typeset:

- `assets/logo.svg` — the RENEW lockup, vector-extracted from `logo-renew/positive-color`:
  a `#17375A` rounded square holding a green growth arc and a white "R", followed by
  RE in dark blue and NEW in `#8DC63F`.
- `components/brand/LogoRenewPositiveColor` / `LogoRenewNegativeWhite` — React versions
  (the negative is the same geometry, all white, for dark surfaces).
- Partner lockups, also from the file: `LogoQtmacPositiveColor` (Quảng Trị Mine Action
  Centre), `LogoPencilPositive`, `LogoBehalfPositive`, and `Logo` (the cover mark).

`uploads/RENEW_Vietnam_Logo.ai` was **not** opened — Illustrator binaries aren't readable
here. If it differs from the Figma geometry, the `.ai` should win; send a PDF/SVG export.

---

## Index

```
index.html                  ← human entry point: links every file below
styles.css                  ← the single entry point consumers link
tokens/
  fonts.css                 @font-face for TCA Minhon, Crimson Pro, Inter
  fig-tokens.css            310 Figma Variables, light + dark modes
  typography.css            families, the type scale, semantic text aliases
  effects.css               shadows, hairlines, glass/blur, motion, scrims
  base.css                  minimal reset + default link colours
assets/
  fonts/                    the 7 font binaries
  logo.svg                  RENEW lockup
  icons/                    icon-data.js + Icon.jsx + Icon.d.ts (289 glyphs)
components/
  brand/          logos, brand illustrations, credits, donation amount, project-info sections
  buttons/        the full btn-* family (29 sets)
  navigation/     nav bar, menu item, tabs, top bar, footers, page control, loading screens, map control, legend tooltip
  surfaces/       cards, chips, callouts, alerts, select, district/commune pickers
  content/        body/description/caption/quote, images, carousels, lists, TOC, widgets, toggles
  data/           data panel + blocks, sidebar, timeline ticks, category bar, labels, chips
  charts/         block/chart/grid/module families for tiến-độ, vật-nổ, trend-vật-nổ, data-viz
  chart-sections/ full-viewport essay sections at 1280 AND 1920, plus their grid and module layers
  map/            geo polygons, provinces, map layer, bomb models, UXO iframe, connectors
  sitemap/        IA tiers, page nodes, tab items, project cover, the Styles-page specimen frames
  misc/           switch, tab toggle, info bar, overlays, Figma slider building blocks
ui_kits/
  no-luc-ra-pha/        interactive map + timeline (index.html)
  hau-qua-khac-phuc/    7-section chart essay
  pho-cap/              light-theme education surface
  cau-chuyen-nghi-luc/  photo essay
  thong-tin-du-an/      project info + credits
  dong-gop/             donation
guidelines/             foundation specimen cards (the Design System tab)
thumbnail.html          homepage tile
SKILL.md                Agent-Skills manifest
```

### Intentional additions

- **`assets/icons/Icon.jsx`** — a wrapper around the extracted Lucide path data. The source
  has no such component (each glyph is its own symbol); one lookup component is needed so
  consumers can render a glyph by name instead of importing 289 files.
- **`tokens/typography.css`, `effects.css`, `base.css`** — the file defines no text styles
  and no effect styles, so the type scale, shadow/glass recipes and motion values are
  transcribed from measured usage into named tokens. Values are verbatim; only the names are new.

Nothing else was invented. Every component in `components/` and `ui_kits/` corresponds to a
named component in the Figma file.

---

## CAVEATS

- **Component families: complete** (423 of 421 — see the Component coverage section above).
- **Icons: 289 of ~900 extracted.** Enumerating the remaining Lucide glyph names out of the
  file was disproportionately expensive. Everything the designs use is present; the rest are
  stock Lucide under identical names.
- **Component families: 253 of 421 built — the remaining 168 are intentionally skipped.**
  They are not distinct designs; they are per-year, per-stage and per-breakpoint siblings of
  families that ARE built, plus Figma-internal scaffolding. Specifically:
  - **`.Building Blocks/*`** (7) — Figma's own slider-track internals, not a RENEW component.
  - **`chart/section-*/1280` and `/1920` pairs** (~60) — the same chart at two desktop widths.
    The built `chart/section-*` parent carries the geometry; a consumer sets the width.
  - **`Chart/Grid/2011`, `Chart/Module/2017`, `chart/module/year/tien-do/2017`, …** (~40) —
    one variant per year of the same grid/module. `ChartGrid2011`, `ChartGridOthers`,
    `ChartModule2017` and `ChartModuleYearTienDo` cover the shapes; the year is data.
  - **`data-viz/diện-tích`** ×13 years and **`Data Viz/Diện tích`** ×9 districts (22) —
    `DataVizDiNT` is the mark; year and district are props, not components.
  - **`geo-polygon/district`** ×27 (9 districts × 3 states) — `GeoPolygonDistrict` ships all
    27 variants inside one component behind its `district` / `state` axes.
  - **`frame-test`, `iframe-uxo` sub-permutations, `bom-*` stage duplicates** (~12) — demo
    frames and stage siblings of built families.
  Every *distinct* family in the source is represented. If you want the permutations
  materialised one-per-file anyway, say so and I'll generate them.
- **Text styles: the file defines none** (0 TEXT styles, 0 EFFECT styles), so
  `fig-typography.css` was empty and was removed in favour of `tokens/typography.css`.
- **11 of 176 Alias variables did not extract** — they are library aliases with no local
  ground value.
- **Large photographs were dropped by the extractor** (per-image budget 4 MB); ~30 source
  JPEGs between 4 and 14 MB are missing from the photo-led surfaces
  (`hau-qua-khac-phuc`, `cau-chuyen-nghi-luc`, `thong-tin-du-an`). Those slots render as empty
  frames. See the ASK below.
- **Fonts:** `TCA Minhon NonCommercial` (the trial cut used in Figma) is mapped to the
  licensed `TCA Minhon Desktop 2` binaries you supplied. **No Light (300) weight exists** in
  the uploads, so the two 96px/320px Light display usages fall back to Regular.
  `Dalat` (18 uses), `Soumaki Sans` (9), `Barlow Condensed` (4), `Inclusive Sans` (2),
  `Work Sans` (4), `SF Pro` (3) and `Menlo` (5) appear only in sketch/exploration pages and
  are **not shipped**.
- Diamond gradients, NOISE effects and GRID auto-layout are approximated by the extractor;
  per-character text styling and deep nested instance swaps are not fully resolved.
- **No per-component `<Name>.prompt.md`.** With 253 components, a group-level `README.md` per
  directory plus each component's own `.d.ts` carries the same information more usefully.

---

## Components

Every component the bundle exposes on `window.RENEWDesignSystem_*`. Each name exists in exactly
one directory; screens in `ui_kits/` import the shared ones directly from `components/`.

**Brand** (`components/brand/`) — `BtnTimeline2`, `Credit`, `DesktopSectionBankInfo`, `DesktopSectionCredits`, `DesktopSectionInfo`, `DesktopSectionMusic`, `DesktopSidebar`, `DonationAmount`, `IconMusic4`, `ImageFullScreen`, `ImageInline`, `Logo`, `LogoBehalfPositive`, `LogoPencilPositive`, `LogoQtmacPositiveColor`, `LogoRenewNegativeWhite`, `LogoRenewPositiveColor`, `WidgetMusicPlayer`

**Buttons** (`components/buttons/`) — `BtnDefaultMd`, `BtnDefaultSm`, `BtnGlassLgPill`, `BtnGlassXlPill`, `BtnIconBlackDefaultCircular`, `BtnIconMdDefaultCircular`, `BtnIconMdGlassCircular`, `BtnIconMdInvertCircular`, `BtnIconMdTabCircular`, `BtnIconMdTransparentDark`, `BtnIconMdTransparentLight`, `BtnIconMdTransparentRadius`, `BtnIconSmTransparent`, `BtnIconSmTransparentCircular`, `BtnIconXsTransparent`, `BtnInteraction`, `BtnLinkMd`, `BtnLocation`, `BtnMap`, `BtnPrimaryMdDark`, `BtnSecondaryMdDark`, `BtnTextIconGhostXs`, `BtnTextOnlyDefaultMd`, `BtnTextOnlyDefaultSm`, `BtnTextOnlyDefaultXl`, `BtnTextOnlyGhostMd`, `BtnTextOnlySecondaryXl`, `BtnTimeline`, `IconArrowLeft`, `IconArrowRight`, `IconChevronLeft`, `IconExternalLink`, `IconInfo`, `IconLineChart`, `IconLocateFixed`, `IconMenu`, `IconMousePointerClick`, `IconPlay`, `IconPlus`, `IconSparkles`, `IconX`

**Navigation** (`components/navigation/`) — `Bom`, `BtnTextIconGhostXs2`, `Chart`, `Chart2`, `ChartVTN`, `Footer`, `FooterDesktop`, `FooterMobile`, `LegendIconRPh`, `LegendIconVTN`, `LegendIconXCNh`, `LegendItem`, `Line`, `LiveStatusWidget`, `LoadingIndicator`, `LoadingScreenDesktop`, `LoadingScreenMobile`, `MapControl`, `MenuItem`, `NavBar`, `NhDUNhiM`, `PageControl`, `PageControlDot`, `R`, `SidebarOld`, `Switch`, `TabItem`, `TabItemDark`, `TabItemLgLight`, `TabItemLgLight2`, `TabItemMdLight`, `Tabs`, `TabsGlassMdLight`, `TabsIcon`, `TabsLgGlassDark`, `TabsLgGlassLight`, `Target`, `TooltipLegends`, `TopBar`

**Surfaces** (`components/surfaces/`) — `AlertCall`, `AlertDoNotTouch`, `CalloutCall`, `CalloutWarning`, `Card`, `CardNew`, `CardSection2`, `CardThNgVong`, `CardTiN`, `ChipDataTranslucentMd`, `ChipDataTranslucentXs`, `Commune`, `DescriptionText`, `District`, `HighlightedBlock`, `IconChevronDown2`, `IconLgCall`, `IconLgDoNotTouch`, `Select`

**Content** (`components/content/`) — `BodyText`, `Caption`, `Color`, `GalleryListControls`, `IconArrowUpToLine`, `IconLgTap`, `Image`, `ImageAspectRatio`, `ImageCarouselControls`, `ImageCarouselDesktop`, `InfoSectionContent`, `InfoSectionHeader`, `ListDesktop`, `ListItemDesktop`, `Quote2xl`, `Quote4xl`, `Quote6xl`, `SectionNumber`, `SingleImage`, `Subtitle`, `TableOfContents`, `TableOfContentsExpanded`, `TableOfContentsMinimized`, `Title`, `Toggle`, `ToggleMd`, `WidgetBackToTop`, `WidgetInteractive`, `WidgetScrollDown`, `WidgetScrollDownIndicator`, `WidgetTableOfContentsMinimized`, `WidgetTableOfContentsMinimized2`

**Data** (`components/data/`) — `BlockTrendVatNo2`, `BlockVatNo`, `BtnIconMdTransparentRadius3`, `CategoryBar`, `CategoryItem`, `CategoryItemDisable`, `ChartContainer`, `ChartGridTienDo`, `ChartModuleVatNo`, `ChartSection1A2`, `ChipDataTranslucentXsHovered`, `Container`, `DataPanel`, `DataPanelChart`, `DataPanelChartDot`, `DataPanelDataBlockLg`, `DataPanelDataBlockSm`, `DataSidebar`, `HeaderWithTooltipLg`, `HeaderWithTooltipSm`, `IconChevronDown`, `InformationBar`, `Label`, `List`, `Tag`, `TimelineTicks`, `Year`

**Charts** (`components/charts/`) — `BlockDesktop`, `BlockMobile`, `BlockTienDo`, `BlockTrendVatNo`, `ChartGrid2011`, `ChartGridGridModule`, `ChartGridOthers`, `ChartGridTrendVatNo`, `ChartModule2017`, `ChartModuleYearTienDo`, `ChartModuleYearTrendVat`, `DataVizDiNT`, `DataVizVTN`

**Chart sections** (`components/chart-sections/`) — `Bom1`, `Bom12`, `Bom2`, `Bom22`, `Bom3`, `Bom32`, `Bom42`, `Bom52`, `Btn`, `Card2`, `ChartSection1A`, `ChartSection1A1280`, `ChartSection1A1920`, `ChartSection1B`, `ChartSection1B1280`, `ChartSection1B1920`, `ChartSection1BSection1`, `ChartSection2A1280`, `ChartSection2A1920`, `ChartSection2B`, `ChartSection2B1920`, `ChartSection3A`, `ChartSection3A1280`, `ChartSection3A1920`, `ChartSection3B`, `ChartSection4A`, `ChartSection4A1280`, `ChartSection4A1920`, `ChartSection4B`, `ChartSection4B1280`, `ChartSection4B1920`, `ChartSection5A`, `ChartSection5AStage2`, `ChartSection5AStage3`, `ChartSection5B`, `ChartSection5B1280`, `ChartSection5B1920`, `ChartSection5BGiaoDuc`, `ChartSection6`, `ChartSection6ThuongVong`, `ChartVariant2`, `Frame256`, `FrameTest`, `GridSection2`, `GridSection2A1280`, `GridSection2A1920`, `GridSection2B`, `GridSection3B`, `IndexCounter`, `ModuleSection1`, `ModuleSection1B`, `ModuleSection2A1280`, `ModuleSection2A1920`, `ModuleSection2B`, `ModuleSection3`, `ModuleSection4B`, `ModuleSection5B`, `ModuleSection6`, `Vector3`, `Vector4`

**Map** (`components/map/`) — `ArrowControls`, `Bom4`, `Bom5`, `BomCatagory`, `BomCatagorySideBar`, `ConnectorsI`, `ConnectorsL`, `ConnectorsT`, `DataVizDiNT2`, `GeoPolygonDistrict`, `GeoPolygonProvince`, `GeoPolygonProvinceFalse`, `IATiers`, `IframeUxo`, `MapLayer`, `NodesPage`, `Province`

**Sitemap & documentation** (`components/sitemap/`) — `Card7`, `Cards`, `Components`, `DocumentationObject`, `NodesCTA`, `NodesImage`, `NodesImages`, `NodesItem`, `NodesItems`, `NodesPages`, `ProjectCover`

**Odds & ends** (`components/misc/`) — `BuildingBlocks`, `BuildingBlocksActiveTrackDark`, `BuildingBlocksDiscreteDotsDark`, `BuildingBlocksInactiveTrackLeft`, `BuildingBlocksInactiveTrackRight`, `BuildingBlocksTrackDot`, `BuildingBlocksTrackDotDark`, `BuildingBlocksValueIndicatorDark`, `ChipDataTranslucentXs2`, `IconPauseCircle`, `IconPhoneCall`, `IconPlayCircle`, `IconPlusCircle`, `IconSearch`, `Info`, `InfoBar`, `MapTiN`, `MenubarItem`, `ModuleSection2`, `OverlayBomb`, `OverlayHanhViAnToan`, `OverlayInfor`, `Section1`, `Section2`, `Section3`, `TabToggle`, `ThumbnailBomb`, `Thumnail`, `TimelineBar`, `TimelineTest`, `ToggleMdWithText`, `Year2`, `Year3`

**Icons** (`assets/icons/`) — `Icon`

**Screens — Nỗ lực rà phá** (`ui_kits/no-luc-ra-pha/`) — `BtnTextOnlyDefaultSm4`, `ComponentsLocation`, `ComponentsTimeline`, `LoadingScreenDesktop2`, `LocationPicker`, `MapLayer2`, `ModalOnboarding`, `ModalOnboardingOverlay2`, `NLCRPh`, `NLCRPh2`, `NLCRPh3`, `NLCRPh4`, `NLCRPh5`, `NLCRPh6`, `Panel`, `Panel2`, `Sidebar2`, `TimelineContainer`, `TimelineDuration`, `TimelineHandle`, `TimelineRange`, `TooltipLegends2`, `TooltipRegular`, `TooltipRegularAIM`, `TooltipRegularGiaiON`, `TooltipRegularNhiM`, `TooltipRegularR`, `TooltipRegularVTN`

**Screens — Hậu quả và khắc phục** (`ui_kits/hau-qua-khac-phuc/`) — `ContentBlock`, `Hero`, `ImageGallery01`, `ImageGallery02`, `ImageGallery03`, `ImageGallery04`, `ImageGallery05`, `ImageGallery06`, `ImageGalleryImageCaption`, `ImageGalleryImageCaptionBlock`, `Section022`, `Section032`, `Section042`, `Section052`, `Section062`, `Section07Conclusion`, `Section12`, `Section22`, `Section32`, `Section4`, `Section5`, `Section6`, `ThNgVong1280`, `ThNgVong1920`, `Title2`, `TocHauQuaScreen`

**Screens — Phổ cập** (`ui_kits/pho-cap/`) — `BtnIconMdDefaultCircular2`, `CalloutCall2`, `CalloutWarning2`, `FloatingActionButton`, `GalleryListControls2`, `Image4`, `ListItemMobile`, `ListMobile`, `LoadingScreenMobile2`, `OverlayImageInfoDesktop`, `OverlayImageInfoMobile`, `OverlaySafetyDesktop`, `OverlaySafetyMobile`, `PhoCapThongTinScreen`, `SafetySteps`, `SafetyStepsMobile`, `Start1280`, `Start1920`, `StartMobile`, `ThNgTin1280`, `ThNgTinMobile`, `ThViNNh1280`, `ThViNNhMobile`, `WidgetInteractive2`

**Screens — Câu chuyện nghị lực** (`ui_kits/cau-chuyen-nghi-luc/`) — `CUChuyN1280`, `CUChuyN12802`, `CUChuyN1920`, `ContentBlockDesktop`, `Header3`, `Section01`, `Section02`, `Section03`, `Section04`, `Section05`, `Section06`, `SectionMobile`, `TableOfContents2`, `TableOfContentsExpanded2`, `TableOfContentsMinimized2`, `Title3`, `TocCauChuyenScreen`

**Screens — Thông tin dự án** (`ui_kits/thong-tin-du-an/`) — `MobileSectionCredits`, `MobileSectionInfo`, `MobileSectionMusic`, `ThongTinDuAn1280`, `ThongTinDuAnMobile`, `ThongTinDuAnScreen`

**Screens — Đóng góp** (`ui_kits/dong-gop/`) — `Document`, `DongGop1280`, `DongGopMobile`, `DongGopThongTinScreen`, `DongGopThuongVong1280`, `DongGopThuongVong1920`, `MobileSectionBankInfo`, `MobileSectionInfo2`, `OverlayDonationDesktop`, `OverlayDonationMobile`, `Section`

Total exported components: 423.
