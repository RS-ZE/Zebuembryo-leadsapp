# Fonts of the lead app

This folder holds the lead app's own copy of its fonts (Ricardo, 04/11/2026: "Yes, self-host").
- **Before:** every time the app opened, it fetched them from Google Fonts. That sent the notebook's IP address and the page address to Google, and without internet the page lost its fonts.
- **Now:** these are the **same files** Google served. Only where they come from changed.

| File | Font | Weight | Bytes | SHA-256 |
|---|---|---|---|---|
| `barlow-400.woff2` | Barlow | 400 (Regular) | 22,196 | `b0a8ad37ac45f5fb22ced461576db72e44e295107aad7a9c8a7a4bad728fd03b` |
| `barlow-500.woff2` | Barlow | 500 (Medium) | 22,008 | `cd759df8ef9efc98fee14307b4eb5ba27f08b1f8f2f3ad2872432e25c89907a8` |
| `barlow-600.woff2` | Barlow | 600 (SemiBold) | 22,772 | `4b52ddd4836b592df0e4832b8286956883cdc651b015126bdd18f184b7f90cc3` |
| `barlow-semi-condensed-500.woff2` | Barlow Semi Condensed | 500 (Medium) | 22,428 | `0d7513795eaf8fdab7f340144841bd2d9fac7d9303c03aa6b525a2c908e9b371` |
| `barlow-semi-condensed-600.woff2` | Barlow Semi Condensed | 600 (SemiBold) | 22,984 | `f158417e9207b5362f9b71a2fe779ce5bb836ad972f38445c3163af39d2c998d` |
| `barlow-semi-condensed-700.woff2` | Barlow Semi Condensed | 700 (Bold) | 23,244 | `fb958c8c20a05552ac8a85d925d96028d52565792650e941a5fe96b6997aa5cb` |

## Where they came from

- **Downloaded 04/11/2026**, from the same stylesheet address the app used: `https://fonts.googleapis.com/css2?family=Barlow:wght@400;500;600&family=Barlow+Semi+Condensed:wght@500;600;700&display=swap`.
- **Which part:** only the basic Latin set. The files come from `fonts.gstatic.com/s/barlow/v13/` and `fonts.gstatic.com/s/barlowsemicondensed/v16/`.
- **Size check:** each file's size was confirmed before the download, and matched after it.
- **Read from inside each file:**
  - family and weight as in the table, version 1.408;
  - "Copyright 2017 The Barlow Project Authors (https://github.com/jpt/barlow)";
  - license address http://scripts.sil.org/OFL.

## License

The fonts are under the **SIL Open Font License 1.1** (http://scripts.sil.org/OFL). We are free to use them and keep them inside our own app. If the font files are ever passed to someone outside, the license text has to go with them, and the fonts can't be sold on their own.

## How the app uses them

- **The rules:** six `@font-face` rules at the top of `acompanhamento-leads.html` point to this folder. They cover the same character range as Google's basic Latin set.
- **Characters outside that set:** they are drawn with the next font in the app's list. The 04/11 data has none, apart from 2 emojis, which Windows draws with its own font anyway.
- **Serve the app, don't open it from disk:** use the bench's `teste\servir.py` now, and the local server later. Browsers may refuse fonts on a page opened straight from disk.
- **Never edit these files.** A new font version means new files, a new row in this table, and a check on the bench.
