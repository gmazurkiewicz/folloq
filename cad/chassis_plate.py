"""AlphaBot bottom plate for 3D printing, with motor stops.

Run:  uv run cad/chassis_plate.py
Out:  cad/out/chassis_plate.step   editable solid (FreeCAD, Fusion, Onshape, ...)
      cad/out/chassis_plate.stl    for the slicer
      cad/out/motor_fit_test.stl   small piece around one motor, to test the fit first
      cad/out/plate_2d.dxf         flat outline and holes (no stops), e.g. for laser cutting
      cad/out/top_view.png         top view of the current parameters

Coordinates (mm): origin at the plate centre, x to the right, y towards the
wavy rear edge, z up. Seen from +z the plate looks like the
original scan. The motor stops stand on the +z face.

Change the parameters below and run again.
"""

import json
from pathlib import Path

import cadquery as cq

import caster

HERE = Path(__file__).resolve().parent
OUT = HERE / "out"

# ---------------------------------------------------------------- plate
THICKNESS = 3.0
HOLE_EXTRA = 0.2      # added to every hole diameter (printed holes come out small)

# Holes measured from the scan, nominal diameter in mm. Each one is used at
# (x, y) and (-x, y). The original plate also had a centre group (five 2.8 mm
# holes and one 6 mm) and four small 2.3 mm holes; they are left out on purpose.
HOLES = [
    # x,     y,      d
    (17.50,  76.90, 3.2),   # rear, three per side
    (26.01,  70.76, 3.2),
    (40.01,  65.79, 3.2),
    (45.75, -11.24, 3.2),   # just in front of the wheel cut-outs
    (17.52, -78.46, 3.2),   # front, three per side
    (27.46, -84.45, 3.2),
    (12.79, -92.63, 3.2),
]

# Wheel cut-out (measured): inner edge at x = +-50, from y = -5.0 to 70.7.
NOTCH_EDGE_X = 50.0
NOTCH_Y_FRONT = -5.0
NOTCH_Y_REAR = 70.7

# ---------------------------------------------------------------- motor stops
# The stops hold the rectangular gearbox. The motor itself sticks out from the
# gearbox towards the robot centre at the front end (the L shape).
GEARBOX_LEN = 42.0    # along y (along the wheel cut-out)
GEARBOX_WIDTH = 14.0  # along x
AXLE_FROM_END = 11.0  # axle distance from the rear short edge of the gearbox
AXLE_Y = (NOTCH_Y_FRONT + NOTCH_Y_REAR) / 2   # axle in the middle of the cut-out

CLEARANCE = 0.3       # gap between gearbox and stop, per side
WALL_T = 2.0          # stop wall thickness
WALL_H = 5.0          # stop height above the plate (keep below the top board)

# The outer wall stands on the plate, its outside face on the cut-out edge, so
# the gearbox sits WALL_T + CLEARANCE inside the cut-out edge.
GEARBOX_OUTER_X = NOTCH_EDGE_X - WALL_T - CLEARANCE

# Inner wall (towards the robot centre): only the rear part, measured from the
# rear end. The front part stays open for the motor.
INNER_WALL_LEN = GEARBOX_LEN / 2

# ---------------------------------------------------------------- front caster
# Boss with the 608 bearing pocket for the swivel caster (see caster.py).
# The fork swings in a circle of about 23 mm radius around this point, under the
# plate; keep it clear of the line sensor board at the front.
CASTER_ON = True
CASTER_XY = (0.0, -45.0)


def plate_outline():
    half = json.loads((HERE / "plate_outline.json").read_text())["half_outline"]
    right = [tuple(p) for p in half]
    left = [(-x, y) for x, y in reversed(right[1:-1])]
    return right + left


def plate_2d_solid():
    plate = cq.Workplane("XY").polyline(plate_outline()).close().extrude(THICKNESS)
    pts = {}
    for x, y, d in HOLES:
        pts.setdefault(d, []).extend([(x, y), (-x, y)])
    for d, p in pts.items():
        cutter = (
            cq.Workplane("XY").pushPoints(p).circle((d + HOLE_EXTRA) / 2)
            .extrude(THICKNESS + 2).translate((0, 0, -1))
        )
        plate = plate.cut(cutter)
    return plate


def box(x0, x1, y0, y1, z0, z1):
    return (
        cq.Workplane("XY")
        .box(x1 - x0, y1 - y0, z1 - z0, centered=False)
        .translate((min(x0, x1), min(y0, y1), z0))
    )


def gearbox_rect():
    y_rear = AXLE_Y + AXLE_FROM_END
    return GEARBOX_OUTER_X - GEARBOX_WIDTH, GEARBOX_OUTER_X, y_rear - GEARBOX_LEN, y_rear


def stop_rects_right():
    """Stop walls of the right motor as (x0, x1, y0, y1); the left one is the mirror image."""
    c, t = CLEARANCE, WALL_T
    x_in, x_out, y_front, y_rear = gearbox_rect()
    # pocket edges (inner faces of the walls)
    px0, px1, py0, py1 = x_in - c, x_out + c, y_front - c, y_rear + c
    rects = [
        (px0 - t, px1 + t, py1, py1 + t),   # rear
        (px0 - t, px1 + t, py0 - t, py0),   # front
        (px1, px1 + t, py0, py1),           # outer
    ]
    if INNER_WALL_LEN > 0:
        rects.append((px0 - t, px0, max(py0, py1 - INNER_WALL_LEN), py1))   # inner, rear part
    return rects


def motor_stops_right():
    z = THICKNESS
    walls = None
    for x0, x1, y0, y1 in stop_rects_right():
        b = box(x0, x1, y0, y1, z, z + WALL_H)
        walls = b if walls is None else walls.union(b)
    return walls


def build():
    walls = motor_stops_right()
    model = plate_2d_solid().union(walls).union(walls.mirror("YZ"))
    if CASTER_ON:
        model = model.union(caster.boss_add(*CASTER_XY)).cut(caster.boss_cut(*CASTER_XY))
    return model


def fit_test(model):
    """Right motor area only, for a quick test print."""
    x_in, _, y_front, y_rear = gearbox_rect()
    m = WALL_T + CLEARANCE + 3
    keep = box(x_in - m, NOTCH_EDGE_X + 1, y_front - m, y_rear + m, -1, THICKNESS + WALL_H + 1)
    return model.intersect(keep)


def top_view(path):
    """Top view (+z) of the current parameters, drawn from the same numbers as the model."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.patches import Circle, Polygon, Rectangle

    fig, ax = plt.subplots(figsize=(7.5, 9.6))
    ax.add_patch(Polygon(plate_outline(), closed=True, fc="#9fc5e8", ec="k", lw=0.8))
    for x, y, d in HOLES:
        for sx in (1, -1):
            ax.add_patch(Circle((sx * x, y), (d + HOLE_EXTRA) / 2, fc="white", ec="k", lw=0.6))
    x_in, x_out, y_front, y_rear = gearbox_rect()
    for sx in (1, -1):
        for x0, x1, y0, y1 in stop_rects_right():
            xa, xb = sorted((sx * x0, sx * x1))
            ax.add_patch(Rectangle((xa, y0), xb - xa, y1 - y0, fc="#e07b00", ec="none"))
        xa, xb = sorted((sx * x_in, sx * x_out))
        ax.add_patch(Rectangle((xa, y_front), xb - xa, y_rear - y_front, fill=False, ls="--", lw=0.8))
        ax.text((xa + xb) / 2, (y_front + y_rear) / 2, f"gearbox\n{GEARBOX_LEN:g}x{GEARBOX_WIDTH:g}",
                ha="center", va="center", fontsize=8)
        ax.plot(sx * (NOTCH_EDGE_X - 1.5), AXLE_Y, "k+", ms=12)
    title = "Top view (+z): plate, holes, motor stops (orange), gearbox (dashed), axle (+)"
    if CASTER_ON:
        cx, cy = CASTER_XY
        ax.add_patch(Circle((cx, cy), caster.BOSS_D / 2, fc="#e07b00", ec="none"))
        ax.add_patch(Circle((cx, cy), caster.CEIL_HOLE / 2, fc="white", ec="k", lw=0.6))
        ax.add_patch(Circle((cx, cy), caster.POCKET_D / 2, fill=False, ls="--", lw=0.8))
        swing = caster.TRAIL + caster.R
        ax.add_patch(Circle((cx, cy), swing, fill=False, ls=":", lw=1.2, ec="#b00"))
        ax.text(cx, cy - swing - 3, f"caster swing r {swing:.0f}", ha="center", va="top", fontsize=8, color="#b00")
        title += "\ncaster boss (orange), bearing pocket (dashed), caster swing under the plate (red dotted)"
    ax.set_title(title, fontsize=9)
    ax.set_aspect("equal")
    ax.autoscale_view()
    ax.margins(0.05)
    ax.grid(alpha=0.3)
    fig.tight_layout()
    fig.savefig(path, dpi=100)
    plt.close(fig)


def main():
    OUT.mkdir(exist_ok=True)
    model = build()
    cq.exporters.export(model, str(OUT / "chassis_plate.step"))
    cq.exporters.export(model, str(OUT / "chassis_plate.stl"), tolerance=0.02, angularTolerance=0.1)
    cq.exporters.export(fit_test(model), str(OUT / "motor_fit_test.stl"), tolerance=0.02, angularTolerance=0.1)
    cq.exporters.export(plate_2d_solid().section(THICKNESS / 2), str(OUT / "plate_2d.dxf"))
    top_view(OUT / "top_view.png")
    bb = model.val().BoundingBox()
    print(f"plate {bb.xlen:.2f} x {bb.ylen:.2f} x {bb.zlen:.2f} mm, volume {model.val().Volume() / 1000:.1f} cm3")
    print(f"written to {OUT}")


if __name__ == "__main__":
    main()
