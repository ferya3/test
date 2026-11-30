#!/bin/sh
# Regenerates the board and every fabrication file (needs KiCad 7: python3-pcbnew + kicad-cli).
set -e
cd "$(dirname "$0")"
B=vacuum-auto.kicad_pcb
python3 make_board.py
python3 check_board.py
rm -rf fab/gerber fab/*.zip && mkdir -p fab/gerber   # keeps the PNG/STEP renders
kicad-cli pcb export gerbers --layers "B.Cu,B.Mask,F.Silkscreen,Edge.Cuts" -o fab/gerber/ $B
kicad-cli pcb export drill --format excellon --excellon-units mm --excellon-separate-th -o fab/gerber/ $B
(cd fab/gerber && zip -q ../vacuum-auto-gerbers.zip *)
# home etching (toner transfer): print at 100% scale, do NOT mirror
kicad-cli pcb export pdf --layers "B.Cu,Edge.Cuts" --black-and-white --exclude-refdes --exclude-value \
    -o fab/toner-transfer-bottom-copper-1to1.pdf $B
kicad-cli pcb export pdf --layers "F.Silkscreen,F.Fab,Edge.Cuts" --black-and-white -o fab/assembly-top.pdf $B
kicad-cli pcb export svg --layers "B.Cu,F.Silkscreen,Edge.Cuts" --page-size-mode 2 --exclude-drawing-sheet -o fab/preview-top.svg $B
kicad-cli pcb export svg --layers "B.Cu,Edge.Cuts" --mirror --black-and-white --page-size-mode 2 --exclude-drawing-sheet -o fab/preview-copper-from-below.svg $B
