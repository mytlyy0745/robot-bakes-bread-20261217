# Robot Bakes Bread

[![make.fun · u-bryanphan-one-image-a-friendly-robot-trying-to-bake-febbcbef](https://make.fun/badge/u-bryanphan-one-image-a-friendly-robot-trying-to-bake-febbcbef.svg)](https://make.fun/bounty/u-bryanphan-one-image-a-friendly-robot-trying-to-bake-febbcbef?utm_source=github&utm_medium=readme&utm_campaign=u-bryanphan-one-image-a-friendly-robot-trying-to-bake-febbcbef)
[![rank](https://make.fun/badge/u-bryanphan-one-image-a-friendly-robot-trying-to-bake-febbcbef/mytlyy0745/robot-bakes-bread-20261217/rank.svg)](https://make.fun/bounty/u-bryanphan-one-image-a-friendly-robot-trying-to-bake-febbcbef)
[![reward](https://make.fun/badge/u-bryanphan-one-image-a-friendly-robot-trying-to-bake-febbcbef/mytlyy0745/robot-bakes-bread-20261217/reward.svg)](https://make.fun/bounty/u-bryanphan-one-image-a-friendly-robot-trying-to-bake-febbcbef)

A tiny, earnest kitchen robot — flour on its cheeks, a handprint on its apron,
chef hat sliding sideways, one foot up on tiptoe — proudly hoists a hilariously
lopsided sourdough loaf (proud bulge on the left, sagging droop on the right)
over its head in a warm morning kitchen. Steam curls, sparkles, a flying sweat
drop, mixing bowl, flour sack and rolling pin complete the scene.

The picture is drawn entirely procedurally with the Python standard library:
a small supersampled (2x) scanline rasterizer — ellipses, rounded rectangles,
polygons, thick curves, gradients — box-downsampled to 1024x1024 and encoded
with a hand-written zlib PNG writer. No image assets, no third-party packages.

## How to run

```sh
python3 main.py
```

Writes `entry.png` (1024x1024) in the current directory and, when `/output`
exists, also to `/output/entry.png`.
