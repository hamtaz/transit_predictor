# ADR-0012: One static page served by the API

- **Status:** Accepted
- **Note:** Superseded in part by [ADR-0014](0014-map.md): map images are loaded from Kartverket.
- **Date:** 2026-12-25
- **Related requirements:** FR5, QA5

## Context

FR5 lists departures with their predicted delay for a given stop and date. The API ([ADR-0010](0010-api-and-serving.md)) can answer that, but only as JSON. Passengers need a page that works on a phone. The project is judged mainly on its pipeline and model, so the page should cost little to build and maintain.

## Options considered

| Option | Pros | Cons |
|---|---|---|
| A: One static page with plain HTML, CSS and JavaScript, served by FastAPI | No build step or new dependency; same origin, so no CORS; nothing new in Docker | No components or type checking; gets messy if the page grows |
| B: React with Vite | Components; widely used | A whole toolchain (Node, bundler, packages) for one page; an extra build stage in Docker |

## Decision

Option A, because FR5 needs one page:

1. `src/api/static/` holds `index.html`, `style.css` and `app.js`. FastAPI serves them at `/` with `StaticFiles`. The API routes are unchanged.
2. No framework, no build step and no CDN. The page loads nothing from other sites. The font, Overpass (SIL Open Font License), is served from `static/fonts/`.
   - **Look:** modelled on road signs, in navy `#131B2B`, steel `#2F4A63` and teal `#5B91A3`, not on AKT's own brand, so that the page is not mistaken for an official AKT service.
3. The page uses the public endpoints only. Since [ADR-0013](0013-trip-planner-and-arrivals.md) these are `/places`, `/trips`, `/arrivals` and `/health`.
4. Times are shown in Europe/Oslo and in whole minutes, whatever time zone the device uses.

## Consequences

- **Easier:** the page is deployed with the API, and `docker compose up -d api` starts both.
- **Harder:** the JavaScript has no automatic tests, only a check that the page and its files are served.
- **Revisit if:** more pages or features make the plain JavaScript hard to maintain.
