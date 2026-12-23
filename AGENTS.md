# AGENTS.md

## Documentation
Keep these docs current when changing pipeline behavior, schemas, sources, or chart styling:
- `README.md`
- `docs/datasources.md`
- `docs/symbology.md`
- `docs/references.md`
- `faa-ais-pmtiles/README.md`
- `faa-ais-pmtiles/reports/dtpp_report.md` (auto-generated via `uv run dtpp-report`; regenerate instead of hand-editing)

## Client Testing
- `client/vite.config.ts` sets `base: "/open-aerocharts/"` for GitHub Pages hosting. Account for this basepath when navigating or testing `client/` in a browser or Playwright.

## Pipeline Commands & Git
- Run `faa-ais-pmtiles/` commands with `uv run ...` inside `faa-ais-pmtiles/`.
- Commit verified changes locally. Never push automatically; provide `git push origin main` to the user.
