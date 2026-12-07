# Home Loading Page Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Full-screen loading overlay with the store logo covering the home until the 3D knife scene is ready, exiting with a 300ms fade.

**Architecture:** `App` owns a `sceneReady` flag; `KnifeScene` reports readiness through a new `onReady` prop (called where it already calls `setReady(true)`, covering success and failure). New presentational `Loader.jsx` renders the overlay; `App` unmounts it 300ms after `sceneReady` flips.

**Tech Stack:** React 19, existing `styles.css`, `assets/logo.png`. No new dependencies.

**Spec:** `docs/superpowers/specs/2026-12-07-home-loading-page-design.md`

## Global Constraints

- Copy: overlay text is exactly `Carregando…`; alt/aria label `Carregando`.
- Colors: overlay background `var(--bg)`, text `var(--mut)` — no new color literals.
- Logo asset: import from `../../../assets/logo.png` (same pattern as `Nav.jsx`).
- No new npm dependencies; repo has no component-render test infra (pure vitest only).
- Site language: pt-BR.

## Review Focus

- Loader stuck forever if the 3D scene errors → `onReady` must fire on the error path too (pinned by wiring test step: both `setReady(true)` sites call `onReady`).
- Loader reappears/flashes on team re-selection → `App` ignores repeat `onReady` calls (state already true).
- Fade-out never completes if component unmounts mid-timeout → cleanup clears the timer.
- Mobile: logo overflows narrow screens → `max-width: min(60vw, 240px)`.
- Overlay blocks clicks during fade → `pointer-events:none` on the hiding class.

---

### Task 1: Loader overlay wired to KnifeScene readiness

**Files:**
- Create: `web/src/components/Loader.jsx`
- Modify: `web/src/components/KnifeScene.jsx` (add `onReady` prop, call at both `setReady(true)` sites, lines ~29-31)
- Modify: `web/src/App.jsx` (loader state + render)
- Modify: `web/src/styles.css` (append loader styles)

**Interfaces:**
- Produces: `Loader({ hiding })` — presentational, renders `<div id="loader">` with logo img, text `Carregando…`, `role="status"`; class `loader--hiding` when `hiding` is true.
- Produces: `KnifeScene({ onReady })` — calls `onReady()` once the model resolves or fails (guarded by the existing `cancelled` flag).
- Consumes: `App` renders `{!loaderGone && <Loader hiding={sceneReady} />}`.

- [ ] **Step 1: Add `onReady` to KnifeScene**

Add prop `onReady`. To avoid re-running the selection `useEffect` (dep array `[selection]`) when App re-renders with a new callback identity, read the latest callback through a ref: `const onReadyRef = useRef(onReady); onReadyRef.current = onReady;`. Call `onReadyRef.current?.()` at both existing `setReady(true)` sites in the selection `useEffect` — the success path and the `catch` path — inside the existing `!cancelled` guards, **and** on the falsy-`applied` path: the early return becomes `if (cancelled) return; if (!applied) { onReadyRef.current?.(); return }` — the no-WebGL stub (`knife-scene.js`) resolves `false`, and the loader must dismiss there too. No dep-array change.

- [ ] **Step 2: Create `web/src/components/Loader.jsx`**

```jsx
import logo from '../../../assets/logo.png'

export default function Loader({ hiding }) {
  return (
    <div id="loader" className={hiding ? 'loader--hiding' : undefined} role="status" aria-label="Carregando">
      <img src={logo} alt="" width="744" height="272" />
      <p>Carregando…</p>
    </div>
  )
}
```

- [ ] **Step 3: Wire in `App.jsx`**

`const [sceneReady, setSceneReady] = useState(false)` and `const [loaderGone, setLoaderGone] = useState(false)`; a `useEffect` that, when `sceneReady && !loaderGone`, sets a 300ms `setTimeout(() => setLoaderGone(true))` with cleanup clearing the timer. Render `{!loaderGone && <Loader hiding={sceneReady} />}` as the first child inside `CartProvider` (z-index puts it above everything anyway). Pass `onReady={() => setSceneReady(true)}` to `KnifeScene` — the callback must carry the boolean: a state setter invoked with no argument sets state to `undefined` (falsy). Repeat calls are harmless.

- [ ] **Step 4: Append loader CSS to `styles.css`**

`#loader`: `position:fixed; inset:0; z-index:9999; background:var(--bg); display:flex; flex-direction:column; gap:16px; align-items:center; justify-content:center; transition:opacity .3s ease;` — logo img `width:min(60vw,240px); height:auto; animation: subtle pulse (opacity .6↔1, ~1.6s ease-in-out infinite alternate)`; `<p>` color `var(--mut)`. `.loader--hiding`: `opacity:0; pointer-events:none;`

- [ ] **Step 5: Verify existing suite and lint still pass**

Run: `cd web && npm test && npm run lint`
Expected: all existing vitest suites PASS, oxlint clean.

- [ ] **Step 6: Manual visual check**

Run: `cd web && npm run dev`, open the home. Expected: overlay with pulsing logo + "Carregando…" covers the page; when the 3D knife finishes loading, it fades out over ~300ms and the home is usable. Confirm on a narrow window (mobile width) the logo fits.

- [ ] **Step 7: Commit**

```bash
git add web/src/components/Loader.jsx web/src/components/KnifeScene.jsx web/src/App.jsx web/src/styles.css docs/superpowers/specs/2026-12-07-home-loading-page-design.md docs/superpowers/plans/2026-12-07-home-loading-page.md
git commit -m "feat: add home loading overlay with store logo until knife scene is ready"
```
