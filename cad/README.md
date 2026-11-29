# AlphaBot bottom plate (3D print)

Parametric copy of the AlphaBot acrylic bottom plate, 3 mm thick, with the original mounting holes and with stops that keep the two gear motors in place (they used to be held by double-sided tape).

![Top view](top_view.png)

| File | What |
|---|---|
| `chassis_plate.py` | CadQuery script with all parameters. Run `uv run cad/chassis_plate.py` |
| `plate_outline.json` | Measured outline, right half (the left half is mirrored) |
| `out/chassis_plate.step` | Editable solid for FreeCAD, Fusion 360, Onshape |
| `out/chassis_plate.stl` | For the slicer |
| `out/motor_fit_test.stl` | Small piece around the right motor, print this first |
| `out/plate_2d.dxf` | Flat outline and holes only, without stops |
| `top_view.png` | Top view of the current parameters |

Coordinates: origin at the plate centre, x to the right, y towards the wavy rear edge, stops on the +z face.

## How it was measured

- Source: a 1200 dpi scan of the original acrylic plate (0.021 mm per pixel). The scan is not kept in the repo; the measured data is in `plate_outline.json` and `HOLES` in the script.
- The scan was rotated by 1.5° and also sheared by 0.65°. The rows of holes were level, but the centre line drifted about 1.9 mm to the side from top to bottom. After both corrections the mirrored hole pairs match within about 0.05 mm and give round numbers (±17.5, ±26.0, ±40.0, ±45.75 mm), so the scale looks right.
- Size: 139.5 × 192.3 mm. Wheel cut-outs: inner edge at x = ±50.0 mm, from y = −5.0 to 70.7 mm.
- Holes: 14 × about 3.2 mm (M3), all symmetric. The original plate also has a centre group (five 2.8 mm holes and one 6 mm) and four small 2.3 mm holes that are not symmetric. They are left out on purpose. `HOLE_EXTRA` (0.2 mm) is added to every hole because printed holes come out small.

## Motor stops

- The stops hold the rectangular gearbox, 42 × 14 mm (`GEARBOX_LEN`, `GEARBOX_WIDTH`). The motor sticks out from the gearbox towards the robot centre at the front end (L shape).
- The axle is 11 mm from the rear short edge of the gearbox and sits in the middle of the wheel cut-out (`AXLE_Y`).
- The outer wall stands on the plate with its outside face on the cut-out edge (x = ±50 mm), so nothing sticks out past the outline. That puts the gearbox 2.3 mm inside the cut-out edge instead of flush with it.
- Walls are 2 mm thick and 5 mm high (`WALL_H`), with 0.3 mm clearance per side. The top board holds the motor from above.
- The inner wall covers only the rear half (`INNER_WALL_LEN`). The front half stays open for the motor.
- Print `motor_fit_test.stl` first. Adjust the gearbox size, `CLEARANCE` and `AXLE_Y` until it fits, and check that the encoder disc clears the rear inner wall.

## Printing

PETG or PLA, flat on the bed with the stops facing up, no supports. 3 walls and 30 % infill are enough for a 3 mm plate.
