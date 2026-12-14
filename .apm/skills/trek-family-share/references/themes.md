# Themes

These four theme token sets come from the retired "Northbound" trips planner
(`DevSecNinja/trips`, `src/apps/planner/index.css`). The family page uses
**mediterranean** for light mode and **cinematic** for dark mode. The other two
are kept here so later Trek reports (briefings, year in review) can reuse them.

All four share these token names:

- `--bg`, `--surface`, `--ink`, `--muted`, `--faint`, `--accent`, `--line`;
- `--hero` (a gradient) and `--hero-ink`;
- `--shadow`, `--radius`, `--display` (heading font);
- `--map-sea-start`, `--map-sea-end` and `--map-land`.

| Token             | mediterranean                                                 | minimal                                   | journal                                               | cinematic                                                     |
| ----------------- | ------------------------------------------------------------- | ----------------------------------------- | ----------------------------------------------------- | ------------------------------------------------------------- |
| `--bg`            | `#f4efe4`                                                     | `#f5f5f3`                                 | `#fff4dc`                                             | `#090b0e`                                                     |
| `--surface`       | `#fffdf7`                                                     | `#ffffff`                                 | `#fffdf7`                                             | `#12161b`                                                     |
| `--ink`           | `#17332d`                                                     | `#191918`                                 | `#2d2446`                                             | `#eee9de`                                                     |
| `--muted`         | `#65746c`                                                     | `#686864`                                 | `#6c5d78`                                             | `#999d9f`                                                     |
| `--faint`         | `#8f9a94`                                                     | `#969691`                                 | `#9988a3`                                             | `#696e72`                                                     |
| `--accent`        | `#df6e4c`                                                     | `#1d5bff`                                 | `#ef4f74`                                             | `#d6aa5f`                                                     |
| `--line`          | `rgba(23,51,45,.13)`                                          | `rgba(25,25,24,.13)`                      | `rgba(45,36,70,.14)`                                  | `rgba(238,233,222,.12)`                                       |
| `--hero`          | `linear-gradient(132deg,#164f48 0%,#257568 55%,#d69569 150%)` | `linear-gradient(135deg,#ffffff,#e9e9e5)` | `linear-gradient(135deg,#fb5e79,#f89c59 56%,#ffd875)` | `linear-gradient(120deg,#101820 0%,#1e3437 50%,#6e5434 130%)` |
| `--hero-ink`      | `#fffaf0`                                                     | `#191918`                                 | `#2d1835`                                             | `#f5efe4`                                                     |
| `--shadow`        | `0 20px 60px rgba(39,63,53,.12)`                              | `0 18px 50px rgba(10,10,10,.07)`          | `8px 10px 0 rgba(73,55,112,.14)`                      | `0 24px 70px rgba(0,0,0,.48)`                                 |
| `--radius`        | `24px`                                                        | `12px`                                    | `20px`                                                | `6px`                                                         |
| `--display`       | Playfair Display, Georgia, serif                              | Manrope, system-ui, sans-serif            | Manrope, system-ui, sans-serif                        | Playfair Display, Georgia, serif                              |
| `--map-sea-start` | `#b8ddd7`                                                     | `#e5e8e8`                                 | `#a9dff2`                                             | `#172a30`                                                     |
| `--map-sea-end`   | `#dcece2`                                                     | `#f3f3f0`                                 | `#d9f5ef`                                             | `#10171d`                                                     |
| `--map-land`      | `#f0deae`                                                     | `#d9d9d4`                                 | `#ffd376`                                             | `#3c4038`                                                     |

## How the planner used them

- **Theme switch.** The planner offered four themes plus **Auto**, which picked
  mediterranean or cinematic from `prefers-color-scheme`. The choice was saved
  in `localStorage`.
- **Per-theme overrides:**
  - minimal hid the decorative hero shapes and used a plain white hero;
  - journal gave cards a hard offset shadow;
  - cinematic darkened the whole page shell.
- **Self-contained files.** Files sent to family can't load web fonts, so they
  fall back to Georgia and the system sans-serif. The `--display` stacks above
  already end in those.
- **Print.** Print styles switch to white backgrounds and dark text, keep each
  day on one page where possible, and can start every day on a new page.
