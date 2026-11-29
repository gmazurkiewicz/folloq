# AlphaBot bottom plate (3D print)

Parametric copy of the AlphaBot acrylic bottom plate, 3 mm thick, with the original mounting holes and with stops that keep the two gear motors in place (they used to be held by double-sided tape).

| File | What |
|---|---|
| `chassis_plate.py` | CadQuery script with all parameters. Run `uv run cad/chassis_plate.py` (packages come from the uv project in the repo root, see the main README) |
| `plate_outline.json` | Measured outline, right half (the left half is mirrored) |
| `out/chassis_plate.step` | Editable solid for FreeCAD, Fusion 360, Onshape |
| `out/chassis_plate.stl` | For the slicer |
| `out/motor_fit_test.stl` | Small piece around the right motor, print this first |
| `out/plate_2d.dxf` | Flat outline and holes only, without stops |
| `out/top_view.png` | Top view of the current parameters (plate, stops, caster boss and swing circle) |

Everything in `out/` is generated and not kept in git, including the pictures; run the scripts to get them.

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

# Front swivel caster (608 bearing)

`caster.py` (run `uv run cad/caster.py`) builds a swivel caster for 18 mm ground clearance (`CLEARANCE_H`). `chassis_plate.py` adds the matching boss to the plate at `CASTER_XY` (default x = 0, y = −45 mm, turn off with `CASTER_ON`).

| File | What | Material |
|---|---|---|
| `out/caster_fork.stl` | Fork with stem | PETG/PLA, upright as exported, no supports, use a brim (small footprint) |
| `out/caster_rim.stl` | Wheel rim, 12 mm | PETG/PLA, flat |
| `out/caster_tire.stl` | Tyre, 16 × 2 mm, stretched over the rim | TPU |
| `out/caster_wheel_pla.stl` | One-piece wheel, 16 mm, no tyre, instead of rim + tyre | PLA/PETG, flat |
| `out/caster_washer.stl` | Clamp washer for the inner race | PETG/PLA |
| `out/caster_boss_test.stl` | Small plate piece with the bearing pocket, print first | same as the plate |
| `out/caster_assembly.step` | All parts in place, with a dummy bearing | |
| `out/caster_view.png` | Side section and 3D view of the assembly | |

How it works:

- The 608 bearing lies flat in a pocket that is open from below, flush with the plate bottom. The boss is 28 mm wide and stands 6 mm above the plate top (plus the screw head). The pocket ceiling is a short circular overhang (4 mm) when the plate is printed flat. The robot weight pushes the outer race up against the pocket ceiling, so a snug push fit (`POCKET_EXTRA`, 0.15 mm) is enough.
- The fork stem goes into the inner race. An M3 screw from the top, through the washer, clamps the inner race between the washer and a thin ring on the fork top. The nut sits in a hex pocket in the fork bottom. The fork top stays 0.5 mm below the plate. If the fork ever tilts, its top edge touches the plate before the tyre does.
- The arms run beside the wheel, not above it. With a 16 mm wheel the gap above the tyre is 2 mm. Trail 14 mm, the parts swing in a 22 mm radius under the plate.
- The front underside of the fork is a 45° ramp (`CHIN_ANGLE`) that starts at the wheel slot, 3.5 mm above the floor, and reaches 10 mm at the swivel axis. Obstacles up to 3.5 mm meet the tyre first; higher ones slide up the ramp instead of hitting a vertical face. The nut pocket opens in the ramp.
- The wheel turns on an M3 screw used as the axle, with a nyloc nut. The fork is 12.9 mm wide and a nyloc nut is 4 mm high, so the axle screw must be M3×18 or M3×20. A partly threaded screw is better: the rim then turns on the smooth shank.

Two wheel options: rim + TPU tyre (better grip, quieter, rolls over small bumps more softly) or the one-piece `caster_wheel_pla.stl` (no TPU needed, harder and louder on tiles, may slip sideways on smooth floors). The tread edges are chamfered 0.8 mm so it swivels more easily. Both have the same size and use the same axle.

Hardware: 608 bearing, 1 × M3×16 screw + M3 nut (swivel), 1 × M3×20 screw + M3 nyloc nut (axle).

Assembly: press the bearing into the boss from below, put the fork stem into it from below, washer and M3×16 from the top, nut in the fork bottom. Tighten until the fork turns freely without play. Stretch the tyre over the rim, put the wheel between the arms with the M3×20 and the nyloc nut, not too tight.

Before printing: check that the swing circle (about 22 mm radius around `CASTER_XY`) is clear of the line sensor board and anything else under the front of the plate, and move `CASTER_XY` if needed. Not yet test-printed.
