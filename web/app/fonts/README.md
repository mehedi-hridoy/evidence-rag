# Self-hosted fonts

Loaded by `app/layout.tsx` through `next/font/local`, so neither `next build` nor the running app
contacts Google Fonts. All three families are licensed under the SIL Open Font License 1.1; the
licence texts are `OFL-Geist.txt` and `OFL-NotoSansBengali.txt` (keep them with the files).

| File | Source | Version | Notes |
|---|---|---|---|
| `Geist-Variable.woff2` | npm `geist`, `dist/fonts/geist-sans/` | 1.10.0 | variable font, weights 100-900 |
| `GeistMono-Variable.woff2` | npm `geist`, `dist/fonts/geist-mono/` | 1.10.0 | variable font, weights 100-900 |
| `NotoSansBengali-400.woff2` | npm `@fontsource/noto-sans-bengali`, `files/noto-sans-bengali-bengali-400-normal.woff2` | 5.3.1 | Bengali subset, regular |
| `NotoSansBengali-600.woff2` | same package, `...-bengali-600-normal.woff2` | 5.3.1 | Bengali subset, semibold |

The Noto Sans Bengali files are the upstream notofonts/bengali design, subset to the Bengali
script by Fontsource. Only weights 400 and 600 are kept (600 is what `font-semibold` uses) to
keep the repo small: about 230 KB in total. To update, download the same files from a newer
package version, replace them here and change the versions above.
