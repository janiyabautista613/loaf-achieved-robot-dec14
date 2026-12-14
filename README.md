# Loaf Achieved: A Flour-Dusted Robot's First Sourdough

[![make.fun](https://make.fun/badge/u-bryanphan-loaf-achieved-a-flour-dusted-robot-s-fd7d35c7.svg)](https://make.fun/competitions/u-bryanphan-loaf-achieved-a-flour-dusted-robot-s-fd7d35c7)
[![rank](https://make.fun/badge/u-bryanphan-loaf-achieved-a-flour-dusted-robot-s-fd7d35c7/janiyabautista613/loaf-achieved-robot-dec14/rank.svg)](https://make.fun/competitions/u-bryanphan-loaf-achieved-a-flour-dusted-robot-s-fd7d35c7)
[![reward](https://make.fun/badge/u-bryanphan-loaf-achieved-a-flour-dusted-robot-s-fd7d35c7/janiyabautista613/loaf-achieved-robot-dec14/reward.svg)](https://make.fun/competitions/u-bryanphan-loaf-achieved-a-flour-dusted-robot-s-fd7d35c7)

Entry for the make.fun bounty "Loaf Achieved: A Flour-Dusted Robot's First
Sourdough". A tiny earnest kitchen robot — chef hat askew, apron and face
dusted white from losing a fight with the flour sack, one glowing eye
squinting with pride — hoists a hilariously lopsided, still-steaming
sourdough loaf overhead on a tilting board, its sagging end sliding toward
the edge while crumbs escape. Warm morning kitchen: arched window, bunting,
shelf of jars, hanging utensils, flour sack and rolling pin on the counter.

The picture is drawn procedurally in pure Python (standard library only, no
Pillow): scanline span-fill shapes rendered at 2x supersampling, box
downsampled to 1024x1024, and written with a hand-rolled PNG encoder
(zlib + struct). Deterministic, no network.

## Run

```sh
MAKEFUN_OUTPUT_DIR=/output python3 main.py
```

Writes `entry.png` (1024x1024 PNG) into `$MAKEFUN_OUTPUT_DIR`
(falling back to `/output`).
