# The Cat Clearly Did Not Knock Over That Mug

[![make.fun bounty](https://make.fun/badge/u-bryanphan-the-cat-clearly-did-not-knock-over-that-d5833c8d.svg)](https://make.fun/bounty/u-bryanphan-the-cat-clearly-did-not-knock-over-that-d5833c8d?utm_source=github&utm_medium=readme&utm_campaign=u-bryanphan-the-cat-clearly-did-not-knock-over-that-d5833c8d)
[![current rank](https://make.fun/badge/u-bryanphan-the-cat-clearly-did-not-knock-over-that-d5833c8d/Zikri167/makefun-cat-mug-d5833c8d-v1/rank.svg)](https://make.fun/bounty/u-bryanphan-the-cat-clearly-did-not-knock-over-that-d5833c8d/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=u-bryanphan-the-cat-clearly-did-not-knock-over-that-d5833c8d)
[![reward](https://make.fun/badge/u-bryanphan-the-cat-clearly-did-not-knock-over-that-d5833c8d/Zikri167/makefun-cat-mug-d5833c8d-v1/reward.svg)](https://make.fun/bounty/u-bryanphan-the-cat-clearly-did-not-knock-over-that-d5833c8d?utm_source=github&utm_medium=readme&utm_campaign=u-bryanphan-the-cat-clearly-did-not-knock-over-that-d5833c8d)

An orange tabby sits bolt upright in a sunny kitchen, paws pressed neatly
together, eyes enormous and shining, mouth perfectly flat. Beside it, a teal
mug lies on its side, still pouring coffee into a glossy puddle that reaches
almost to one suspiciously stained front paw. The cat did not touch it. The
cat has never touched anything. The cat is, frankly, offended by the question.

## How it works

`main.py` is a single deterministic, offline, standard-library-only Python
program. It contains its own scanline rasterizer (ellipses, polygons, rounded
rectangles, thick strokes and beziers, alpha blending, 2x supersampling for
anti-aliasing), its own stroke font for the caption, and its own PNG encoder.
No image assets, no system fonts, no network.

## Run

```sh
python3 main.py
```

This writes a 1024x1024 `entry.png` to `/output/` when that directory is
writable, and to the current working directory otherwise.

Two environment switches render variants without editing code:

A plain run already produces the final picture: the caption plate is on and
the cat's gaze slides sideways toward the mug. The switches only exist for
rendering the other variants:

- `CAT_MUG_CAPTION=0` removes the caption plate (default: caption on).
- `CAT_MUG_GAZE=stare` points the gaze straight at the viewer instead
  (default: `glance`, sideways toward the mug).
