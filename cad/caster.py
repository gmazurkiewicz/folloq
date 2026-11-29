"""Swivel caster for the front of the AlphaBot plate, built around a 608 bearing.

Run:  uv run cad/caster.py
Out:  cad/out/caster_fork.stl      fork with stem (PETG/PLA, upright, no supports)
      cad/out/caster_rim.stl       wheel rim (PETG/PLA)
      cad/out/caster_tire.stl      tyre (TPU, stretched over the rim)
      cad/out/caster_wheel_pla.stl one-piece wheel without tyre (PLA/PETG), instead of rim + tyre
      cad/out/caster_washer.stl    clamp washer for the bearing inner race
      cad/out/caster_boss_test.stl small piece of plate with the bearing pocket, to test the fit
      cad/out/caster_assembly.step everything in place, with a dummy bearing
      cad/out/caster_view.png      side section and 3D view of the assembly

How it works
- The 608 bearing (22 x 8 x 7) lies flat in a pocket in a boss on top of the
  plate. The pocket is open from below; the bearing bottom face is flush with
  the plate bottom. The robot weight goes plate -> pocket ceiling -> outer race
  -> balls -> inner race -> fork, so the bearing is pushed up into the pocket.
- The fork stem sits in the inner race. An M3 screw from the top, through a
  washer that touches only the inner race, clamps the inner race between the
  washer and a thin ring on the fork top. The nut sits in a hex pocket in the
  fork bottom.
- The fork has no crown above the wheel: the arms pass beside the wheel, so the
  wheel can be almost as tall as the ground clearance (17 mm for 18 mm).
- The wheel turns on an M3 screw (axle) with a nyloc nut.

Coordinates (mm): swivel axis = z axis, floor at z = 0, plate bottom at
z = CLEARANCE_H (= SEAT_Z, the bearing face). The wheel trails towards +x, so
when the robot drives forward the fork moves towards -x.

Hardware: 1x 608 bearing, 1x M3x16 screw + M3 nut (swivel),
          1x M3x20 screw + M3 nyloc nut (axle; fork 12.9 mm + nut 4 mm).
"""

import math
from pathlib import Path

import cadquery as cq

HERE = Path(__file__).resolve().parent
OUT = HERE / "out"

# ---------------------------------------------------------------- robot
CLEARANCE_H = 18.0    # floor to plate bottom (measured)
PLATE_T = 3.0         # plate thickness (same as chassis_plate.py THICKNESS)
TOP_GAP = 0.5         # gap between fork top and the bearing face

# ---------------------------------------------------------------- 608 bearing
BRG_OD = 22.0
BRG_ID = 8.0
BRG_W = 7.0
BRG_INNER_LAND = 12.0  # outer diameter of the inner race (approx.)
BRG_OUTER_LAND = 19.0  # inner diameter of the outer race (approx.)

POCKET_EXTRA = 0.15   # added to BRG_OD for the pocket: snug push fit. Tune with the boss test.
BOSS_WALL = 3.0       # boss wall around the bearing
BOSS_CEIL = 2.0       # ceiling above the bearing
CEIL_HOLE = 14.0      # hole in the ceiling: > inner race land, < outer race land

STEM_D = BRG_ID - 0.1  # fork stem in the inner race
STEM_SHORT = 0.3       # stem shorter than the bearing so the washer clamps the race
RING_D = 11.0          # ring on the fork top, touches only the inner race
WASHER_OD = 11.0
WASHER_T = 2.0

# ---------------------------------------------------------------- wheel
TIRE_OD = 16.0        # wheel diameter; gap above the wheel = SEAT_Z - TIRE_OD
TIRE_T = 2.0          # tyre thickness (TPU)
TIRE_STRETCH = 0.4    # tyre inner diameter smaller than the rim by this
WHEEL_W = 7.0         # rim width (tyre is a bit narrower, between the flanges)
FLANGE_T = 0.6        # rim side flanges that keep the tyre in place
FLANGE_H = 0.6        # flange height above the rim surface
HUB_BOSS_D = 6.0      # small bosses on the hub sides, less friction against the arms
HUB_BOSS_T = 0.25
AXLE_HOLE_RIM = 3.4   # wheel turns on the M3 screw
SOLID_EDGE_CHAMFER = 0.8  # tread edges of the one-piece wheel (easier swivel, prints flat)
AXLE_HOLE_ARM = 3.2

# ---------------------------------------------------------------- fork
ARM_T = 2.5           # arm thickness
SIDE_PLAY = 0.2       # play per side between hub boss and arm
TRAIL = 14.0          # horizontal distance swivel axis -> wheel axle
ARM_R = 4.5           # arm end radius around the axle
WHEEL_GAP = 0.7       # clearance around the tyre inside the fork
CROWN_R = 6.5         # fork body radius around the swivel axis
CHIN_ANGLE = 45.0     # front underside of the fork, degrees from the floor (obstacles slide up it)
NUT_AF = 5.5          # M3 nut across flats
NUT_POCKET_TOP = 15.5  # z of the nut pocket ceiling (pocket open from below, through the chin)

# derived
R = TIRE_OD / 2
RIM_D = TIRE_OD - 2 * TIRE_T
SEAT_Z = CLEARANCE_H
FORK_TOP = SEAT_Z - TOP_GAP
FORK_BOTTOM = R - ARM_R
ARM_IN = WHEEL_W / 2 + HUB_BOSS_T + SIDE_PLAY   # inner face of an arm, |y|
ARM_OUT = ARM_IN + ARM_T
CHIN_X0 = TRAIL - math.sqrt((R + WHEEL_GAP) ** 2 - (R - FORK_BOTTOM) ** 2)  # ramp start
POCKET_D = BRG_OD + POCKET_EXTRA
BOSS_D = POCKET_D + 2 * BOSS_WALL
BOSS_H = BRG_W + BOSS_CEIL                      # boss height above the plate bottom


def cyl_y(d, w, x, z):
    """Cylinder along y, centred on y = 0, axis at (x, z)."""
    return cq.Workplane("XZ").center(x, z).circle(d / 2).extrude(w / 2, both=True)


def fork():
    # side profile (xz), extruded over the full fork width
    side = (
        cq.Workplane("XZ")
        .moveTo(0, FORK_BOTTOM)
        .lineTo(TRAIL, FORK_BOTTOM)
        .threePointArc((TRAIL + ARM_R, R), (TRAIL, R + ARM_R))
        .lineTo(TRAIL - ARM_R, FORK_TOP)
        .lineTo(0, FORK_TOP)
        .close()
        .extrude(ARM_OUT, both=True)
    )
    crown = (
        cq.Workplane("XY").workplane(offset=FORK_BOTTOM)
        .circle(CROWN_R).extrude(FORK_TOP - FORK_BOTTOM)
    )
    body = side.union(crown)
    # keep the crown within the arm width
    body = body.intersect(
        cq.Workplane("XY").box(100, 2 * ARM_OUT, 100, centered=(True, True, False))
    )
    # chin: cut everything below a sloped plane at the front, so an obstacle
    # meets a ramp instead of a vertical face. The ramp starts where the wheel
    # slot meets the fork bottom and rises towards -x.
    t = math.tan(math.radians(CHIN_ANGLE))
    x0 = CHIN_X0
    chin = (
        cq.Workplane("XZ")
        .polyline([(x0, FORK_BOTTOM), (x0 - 40, FORK_BOTTOM + 40 * t), (x0 - 40, -10), (x0, -10)])
        .close().extrude(ARM_OUT + 1, both=True)
    )
    body = body.cut(chin)
    # slot for the wheel
    body = body.cut(cyl_y(TIRE_OD + 2 * WHEEL_GAP, 2 * ARM_IN, TRAIL, R))
    body = body.cut(
        cq.Workplane("XY").box(30, 2 * ARM_IN, 30, centered=(False, True, False))
        .translate((TRAIL, 0, -1))
    )
    # ring + stem on top
    ring = cq.Workplane("XY").workplane(offset=FORK_TOP).circle(RING_D / 2).extrude(TOP_GAP)
    stem = (
        cq.Workplane("XY").workplane(offset=SEAT_Z)
        .circle(STEM_D / 2).extrude(BRG_W - STEM_SHORT)
        .faces(">Z").edges().chamfer(0.4)
    )
    body = body.union(ring).union(stem)
    # M3 through the axis, nut pocket from below
    body = body.cut(cq.Workplane("XY").circle(3.3 / 2).extrude(50))
    body = body.cut(
        cq.Workplane("XY").workplane(offset=FORK_BOTTOM - 1)
        .polygon(6, (NUT_AF + 0.3) / 0.8660254).extrude(NUT_POCKET_TOP - FORK_BOTTOM + 1)
    )
    # axle hole
    body = body.cut(cyl_y(AXLE_HOLE_ARM, 2 * ARM_OUT + 2, TRAIL, R))
    return body


def rim():
    w0 = WHEEL_W / 2
    core = cyl_y(RIM_D, WHEEL_W, TRAIL, R)
    fl = RIM_D + 2 * FLANGE_H
    for s in (-1, 1):
        f = (
            cq.Workplane("XZ").workplane(offset=-s * (w0 - FLANGE_T / 2))
            .center(TRAIL, R).circle(fl / 2).extrude(FLANGE_T / 2, both=True)
        )
        core = core.union(f)
    core = core.union(cyl_y(HUB_BOSS_D, WHEEL_W + 2 * HUB_BOSS_T, TRAIL, R))
    return core.cut(cyl_y(AXLE_HOLE_RIM, 20, TRAIL, R))


def wheel_solid():
    """One-piece wheel without a tyre, same size as rim + tyre."""
    w = cq.Workplane("XZ").circle(TIRE_OD / 2).extrude(WHEEL_W / 2, both=True)
    w = w.edges().chamfer(SOLID_EDGE_CHAMFER)
    w = w.union(cq.Workplane("XZ").circle(HUB_BOSS_D / 2).extrude(WHEEL_W / 2 + HUB_BOSS_T, both=True))
    w = w.cut(cq.Workplane("XZ").circle(AXLE_HOLE_RIM / 2).extrude(20, both=True))
    return w.translate((TRAIL, 0, R))


def tire():
    w = WHEEL_W - 2 * FLANGE_T - 0.2
    return cyl_y(TIRE_OD, w, TRAIL, R).cut(cyl_y(RIM_D - TIRE_STRETCH, w + 2, TRAIL, R))


def washer():
    z = SEAT_Z + BRG_W
    return (
        cq.Workplane("XY").workplane(offset=z)
        .circle(WASHER_OD / 2).circle(3.4 / 2).extrude(WASHER_T)
    )


def bearing_dummy():
    return (
        cq.Workplane("XY").workplane(offset=SEAT_Z)
        .circle(BRG_OD / 2).circle(BRG_ID / 2).extrude(BRG_W)
    )


# ---------------------------------------------------------------- plate side
def boss_add(x=0.0, y=0.0):
    """Material to add to the plate (plate bottom at z = 0)."""
    return cq.Workplane("XY").center(x, y).circle(BOSS_D / 2).extrude(BOSS_H)


def boss_cut(x=0.0, y=0.0):
    """Material to remove from the plate (pocket + ceiling hole)."""
    pocket = (
        cq.Workplane("XY").workplane(offset=-1).center(x, y)
        .circle(POCKET_D / 2).extrude(BRG_W + 1)
    )
    hole = cq.Workplane("XY").center(x, y).circle(CEIL_HOLE / 2).extrude(BOSS_H + 1)
    return pocket.union(hole)


def boss_test(s=BOSS_D + 8):
    """Boss on a square of plate (side s), to test the bearing fit."""
    sq = cq.Workplane("XY").rect(s, s).extrude(PLATE_T)
    return sq.union(boss_add()).cut(boss_cut())


def place_plate_part(part):
    """Move a plate-frame part (plate bottom z = 0) into the caster frame."""
    return part.translate((0, 0, CLEARANCE_H))


def caster_view(path, parts):
    """Side section at y = 0 and a 3D view from below-front. parts: [(workplane, colour)]."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    import numpy as np
    from matplotlib.patches import Polygon
    from mpl_toolkits.mplot3d.art3d import Poly3DCollection

    def outline(wire, n):
        return [(wire.positionAt(i / n).x, wire.positionAt(i / n).z) for i in range(n)]

    fig = plt.figure(figsize=(14, 6.5))
    ax = fig.add_subplot(1, 2, 1)
    slab = cq.Workplane("XY").box(200, 0.02, 200)
    for part, col in parts:
        sl = part.intersect(slab)
        for face in sl.faces("<Y").vals() if sl.vals() else []:
            ax.add_patch(Polygon(outline(face.outerWire(), 300), closed=True, fc=col, ec="k", lw=0.5))
            for iw in face.innerWires():
                ax.add_patch(Polygon(outline(iw, 200), closed=True, fc="white", ec="k", lw=0.5))
    ax.axhline(0, color="k", lw=1)
    ax.set_xlim(-22, 30)
    ax.set_ylim(-2, 30)
    ax.set_aspect("equal")
    ax.set_title("Section at y = 0 (side view, robot drives towards -x)")
    ax.set_xlabel("x [mm]")
    ax.set_ylabel("z [mm] (floor = 0)")
    ax.grid(alpha=0.3)

    light = np.array([0.4, -0.5, -0.75])
    light /= np.linalg.norm(light)
    ax3 = fig.add_subplot(1, 2, 2, projection="3d")
    for part, col in parts:
        base = np.array(matplotlib.colors.to_rgba(col))
        alpha = 0.35 if col == PLATE_COLOUR else 1.0
        for solid in part.vals():
            vs, tris = solid.tessellate(0.1, 0.3)
            tri = [[(vs[i].x, vs[i].y, vs[i].z) for i in t] for t in tris]
            if not tri:
                continue
            cols = []
            for a, b, c in (map(np.array, t) for t in tri):
                n = np.cross(b - a, c - a)
                nn = np.linalg.norm(n)
                k = 0.45 + 0.55 * abs(n @ light) / nn if nn > 1e-12 else 0.7
                rgba = base.copy()
                rgba[:3] *= k
                rgba[3] = alpha
                cols.append(rgba)
            ax3.add_collection3d(Poly3DCollection(tri, facecolors=cols, edgecolors="none"))
    ax3.set_xlim(-20, 28)
    ax3.set_ylim(-24, 24)
    ax3.set_zlim(0, 30)
    ax3.set_box_aspect((48, 48, 30))
    ax3.view_init(elev=-18, azim=-60)
    ax3.set_title("3D (from below-front)")
    fig.tight_layout()
    fig.savefig(path, dpi=110)
    plt.close(fig)


PLATE_COLOUR = "#9cc3e6"


def main():
    OUT.mkdir(exist_ok=True)
    stl = dict(tolerance=0.01, angularTolerance=0.1)
    f, r, t, w = fork(), rim(), tire(), washer()

    # print orientation: everything flat on the bed
    cq.exporters.export(f.translate((0, 0, -FORK_BOTTOM)), str(OUT / "caster_fork.stl"), **stl)
    cq.exporters.export(
        r.translate((-TRAIL, 0, -R)).rotate((0, 0, 0), (1, 0, 0), 90)
        .translate((0, 0, WHEEL_W / 2 + HUB_BOSS_T)),
        str(OUT / "caster_rim.stl"), **stl)
    tw = WHEEL_W - 2 * FLANGE_T - 0.2
    cq.exporters.export(
        t.translate((-TRAIL, 0, -R)).rotate((0, 0, 0), (1, 0, 0), 90).translate((0, 0, tw / 2)),
        str(OUT / "caster_tire.stl"), **stl)
    cq.exporters.export(
        wheel_solid().translate((-TRAIL, 0, -R)).rotate((0, 0, 0), (1, 0, 0), 90)
        .translate((0, 0, WHEEL_W / 2 + HUB_BOSS_T)),
        str(OUT / "caster_wheel_pla.stl"), **stl)
    cq.exporters.export(w.translate((0, 0, -SEAT_Z - BRG_W)), str(OUT / "caster_washer.stl"), **stl)
    cq.exporters.export(boss_test(), str(OUT / "caster_boss_test.stl"), **stl)

    asm = (
        cq.Assembly()
        .add(f, name="fork", color=cq.Color("orange"))
        .add(r, name="rim", color=cq.Color(0.5, 0.5, 0.5))
        .add(t, name="tire", color=cq.Color(0.1, 0.1, 0.1))
        .add(w, name="washer", color=cq.Color("orange"))
        .add(bearing_dummy(), name="bearing_608", color=cq.Color(0.75, 0.75, 0.78))
        .add(place_plate_part(boss_test(2 * (TRAIL + R) + 6)), name="plate_piece", color=cq.Color(0.6, 0.75, 0.9))
    )
    asm.save(str(OUT / "caster_assembly.step"))
    caster_view(OUT / "caster_view.png", [
        (f, "#e07b00"), (t, "#222222"), (r, "#888888"), (w, "#e07b00"),
        (bearing_dummy(), "#c0c0c8"), (place_plate_part(boss_test(2 * (TRAIL + R) + 6)), PLATE_COLOUR),
    ])

    print(f"wheel {TIRE_OD} mm, gap wheel top -> plate {SEAT_Z - TIRE_OD:.1f} mm")
    zc = FORK_BOTTOM + CHIN_X0 * math.tan(math.radians(CHIN_ANGLE))
    print(f"chin {CHIN_ANGLE:.0f} deg from z = {FORK_BOTTOM:.1f} at x = {CHIN_X0:.1f}, z = {zc:.1f} at the swivel axis")
    print(f"trail {TRAIL} mm, swing radius {TRAIL + R:.1f} mm")
    print(f"boss {BOSS_D:.1f} mm dia, {BOSS_H - PLATE_T:.1f} mm above the plate top")
    print(f"written to {OUT}")


if __name__ == "__main__":
    main()
