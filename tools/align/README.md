# Photo alignment pipeline (one-off, kept for reproducibility)

Board frame: front view, USB-C on the right, origin = top-left board corner, mm.
Stitched images in `docs/img/stitched_*.jpg` are 200 px/mm with the board origin at pixel (220, 220):
`mm = (px - 220) / 200`.

1. `t1.py` – SIFT-register the bare front (014012) onto the populated front on the mat (013230, rotated 180°).
2. `t3.py` – rotate/scale to the canonical frame (100 px/mm, 1 mm margin). Scale from STM32 pin pitch (0.5 mm = 54.7 px → 109.4 px/mm).
3. `t6.py` – back (013240, mirrored) fitted from hand-picked through features (mounting hole, USB-C shell slots, U2/U4 via grids).
4. `mosaic.py front|bare|back` – SIFT-register every close-up onto the canonical frame and blend into a 200 px/mm mosaic.
5. `backfeat2.py` – detect back vias / test pads; `viafit2.py` – match back vias to the tented via dots on the bare front
   (68/107 matched, 0.03 mm RMS). The resulting affine (`back_fix_mm.json`, ~1.2 % scale) is applied to the back mosaic and
   to all back coordinates.
6. `pads.py` – detect copper pads on the bare-front mosaic (`pads.json`, includes some silkscreen false positives).

Scripts were run from `pics/` with a scratch directory argument; paths are not cleaned up.
