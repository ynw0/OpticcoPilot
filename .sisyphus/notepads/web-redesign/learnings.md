# Web Redesign Notepad

## Design System Specification (Single Source of Truth)

### Color Tokens
```css
--bg-deep: #060b1a;
--surface-glass: rgba(15, 23, 50, 0.85);
--accent-laser: #00e5a0;
--accent-coating: #7c8aff;
--highlight-amber: #ffb347;
--text-primary: #e0e6f0;
--text-secondary: #8892b0;
--border-glass: rgba(100, 140, 255, 0.15);
--shadow-glow: 0 0 20px rgba(0, 229, 160, 0.15);
```

### Light Theme Tokens
```css
--bg-deep: #f0f4f8;
--surface-glass: rgba(255, 255, 255, 0.85);
--text-primary: #1a2332;
--text-secondary: #4a5568;
--border-glass: rgba(100, 140, 255, 0.25);
```

### Layout Classes
- `.app-layout` — flex container, sidebar + workspace
- `.sidebar` — 260px wide, glass panel, vertical nav
- `.workspace` — flex-grow, scrollable content area
- `.glass-panel` — backdrop-filter: blur(12px), bg: var(--surface-glass), border: 1px solid var(--border-glass)
- `.coating-bg` — optical coating interference pattern (animated CSS radial gradients)
- `.grid-bg` — subtle precision grid overlay

### Component Classes
- `.nav-link` — sidebar navigation items
- `.btn-primary` — accent-laser bg, dark text
- `.btn-secondary` — glass panel, accent border
- `.input-field` — glass panel input
- `.card` — glass panel card with hover glow
- `.status-bar` — bottom status indicator bar

### Fonts
- Display: Audiowide (fallback: fantasy)
- Body: Fira Code (fallback: monospace)
- Chinese: system-ui, "Microsoft YaHei", "PingFang SC"

## Critical Context
- All work under C:\OpticCopilot
- Must work offline (zero CDN)
- Jinja2 templates in src/opticcopilot/web/templates/
- CSS in src/opticcopilot/web/static/style.css
- Fonts in src/opticcopilot/web/static/fonts/
- Vendor JS already in src/opticcopilot/web/static/vendor/
