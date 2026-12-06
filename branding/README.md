# TravigoPMS brand assets

The mark: a geometric **TP** monogram.

## Palette

| Token | Hex | Use |
|---|---|---|
| Travigo Teal | `#00A090` | mark, PMS tag, primary buttons, selected states |
| Brand hover | `#008072` | primary hover |
| Soft teal | `#eef8f6` / `#d5efe9` | selected / chip fills |
| Ink Navy | `#001828` | wordmark "Travigo" |
| Warm paper | `#f8f6f3` | light app canvas |
| Ink | `#1a1816` | body and titles |
| Black | `#000000` | brand boards |

SPA tokens live in `frontend/src/index.css` (`@theme`) and the light presentation layer in `frontend/src/pms-light.css`.

## Files

- `kamra-mark.svg` / `travigo-mark.svg` — square icon (favicons, app icons)
- `kamra-horizontal.svg` / `travigo-horizontal.svg` — mark + wordmark
- `kamra-square.svg` / `travigo-square.svg` — stacked lockup
- `png/` — rendered exports (mark 512/1024, square 1024, horizontal, favicon-32, apple-touch-180)
- `source/travigo-pms-original.png` — original raster reference

Asset filenames under `kamra-*` are kept so existing `/assets/kamra/…` URLs keep working.
