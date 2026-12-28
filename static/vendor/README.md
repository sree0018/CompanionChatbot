# Vendored front-end libraries

Everything the browser loads comes from our own server (the content-security-policy is `default-src 'self'`),
so third-party assets are copied here, pinned and licensed. All are free and open source. Nothing is loaded from a CDN
and there is no build step.

| What | Package and version | Licence | Used for |
|---|---|---|---|
| Font | `@fontsource-variable/atkinson-hyperlegible-next` 6.0.0 (Braille Institute's Atkinson Hyperlegible Next, Latin subset, one variable file for every weight) | SIL OFL 1.1 | all text; designed for legibility |
| Display font | `@fontsource/young-serif` 6.0.1 (Young Serif, Latin subset, regular weight) | SIL OFL 1.1 | headings and the Nearlight wordmark |
| Icons | `lucide-static` 1.96.0, only the 23 icons we use, built into `static/icons.svg` | ISC | buttons and headings |

SHA-256 of the font files:

* `fonts/atkinson-hyperlegible-next-latin-wght-normal.woff2`: `0a86f2809c02d36f64c82fb06bab8feb83f7148d6debfcc1d173617d8f537c5d`
* `fonts/young-serif-latin-400-normal.woff2`: `587fb7e3f4c7755d95f1652270f88567f61420c67df855bb73f5a40b294237d5`

Licence texts are in `licenses/`.

## Updating

* **Icons:** add the name to `ICONS` in `scripts/build_icon_sprite.py`, then run it against Lucide's `icons/` folder
  (`npm pack lucide-static`, unpack, point the script at `package/icons`). `tests/test_ui.py` fails if an icon used in a
  template or script is missing from the sprite.
* **Font:** replace the `.woff2` and its licence, update the version above. These files are served with a one-year
  `immutable` cache header (see `GuardMiddleware.cache_policy`), so if you change the font's content, also change its file name.

## Tested with, but not shipped

[axe-core](https://github.com/dequelabs/axe-core) (MPL-2.0) was used to audit every page for WCAG 2.2 AA problems, in light and dark.
It is not part of the app.
