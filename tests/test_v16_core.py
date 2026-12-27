"""v0.16 without the window: pressures in pascals, more checks in reports, scenarios compared, mesh sensitivity."""

import json

import pytest

from easyfoam import casegen
from easyfoam.examples import pipe, weir
from easyfoam.foam.boundaryfile import Patch
from easyfoam.model import FORMAT_VERSION, PROJECT_FILE, Boundary, Project

# --- the pressure at a boundary, in pascals ---------------------------------------------------------------------------


def _outlet_value(project: Project, field: str) -> str:
    patches = [Patch("inlet", "patch", 10, 0), Patch("outlet", "patch", 10, 10), Patch("walls", "wall", 10, 20)]
    text = casegen.setup_files(project, patches)[f"0/{field}"]
    block = text[text.index("outlet") :]
    return block[block.index("value") : block.index(";", block.index("value"))]


def test_a_pressure_in_pascals_reaches_the_solver_divided_by_the_density():
    project = pipe("pipe")
    project.physics.rho = 998.0
    project.boundaries["outlet"] = Boundary(kind="pressureOutlet", pressure=4990.0)
    assert float(_outlet_value(project, "p").split()[-1]) == pytest.approx(5.0)


def test_a_free_surface_run_takes_the_pascals_as_they_are():
    project = weir("weir")
    project.boundaries["outlet"] = Boundary(kind="pressureOutlet", pressure=250.0)
    assert float(_outlet_value(project, "p_rgh").split()[-1]) == pytest.approx(250.0)


def test_an_older_project_keeps_its_pressure_when_opened(tmp_path):
    old = pipe("pipe").to_dict()
    old["format_version"] = 1
    old["physics"]["rho"] = 998.0
    old["boundaries"]["outlet"] = {"kind": "pressureOutlet", "pressure": 2.0}  # p/rho, as 0.15 wrote it
    (tmp_path / PROJECT_FILE).write_text(json.dumps({**old, "saved_by": "0.15.0"}), encoding="utf-8")
    project = Project.load(tmp_path)
    assert project.boundaries["outlet"].pressure == pytest.approx(1996.0)  # the same pressure, now in pascals
    assert project.format_version == FORMAT_VERSION
    assert float(_outlet_value(project, "p").split()[-1]) == pytest.approx(2.0)  # and the same run
    project.save(tmp_path)
    again = Project.load(tmp_path)
    assert again.boundaries["outlet"].pressure == pytest.approx(1996.0)  # not converted a second time
    assert old["boundaries"]["outlet"]["pressure"] == 2.0  # the data handed in is left alone


def test_an_older_free_surface_project_is_not_converted():
    old = weir("weir").to_dict()
    old["format_version"] = 1
    old["boundaries"]["outlet"] = {"kind": "pressureOutlet", "pressure": 300.0}
    assert Project.from_dict(old).boundaries["outlet"].pressure == 300.0


def test_a_copy_of_a_project_in_memory_is_not_converted():
    project = pipe("pipe")
    project.boundaries["outlet"] = Boundary(kind="pressureOutlet", pressure=1200.0)
    assert Project.from_dict(project.to_dict()).boundaries["outlet"].pressure == 1200.0


# --- animations -------------------------------------------------------------------------------------------------------


def _frames(count, height=91, width=121):
    import numpy as np

    for i in range(count):
        frame = np.full((height, width, 3), 240, np.uint8)
        frame[20:60, 10 + 5 * i : 30 + 5 * i] = (31, 119, 180)  # a block that moves to the right
        yield frame


def test_an_animation_is_saved_as_a_gif_with_every_frame(tmp_path):
    from PIL import Image

    from easyfoam.movie import Movie

    with Movie(tmp_path / "run.gif", fps=5) as film:
        for frame in _frames(6):
            film.add(frame)
    with Image.open(tmp_path / "run.gif") as gif:
        assert gif.n_frames == 6 and gif.size == (120, 90)  # cut to an even width and height
        assert gif.info["duration"] == 200


def test_an_animation_is_saved_as_a_video(tmp_path):
    import imageio_ffmpeg

    from easyfoam.movie import Movie, mp4_ready

    assert mp4_ready()
    with Movie(tmp_path / "run.mp4", fps=10) as film:
        for frame in _frames(12):
            film.add(frame)
    reader = imageio_ffmpeg.read_frames(str(tmp_path / "run.mp4"))
    about = next(reader)
    reader.close()
    assert about["size"] == (120, 90) and about["fps"] == pytest.approx(10)
    assert imageio_ffmpeg.count_frames_and_secs(str(tmp_path / "run.mp4"))[0] == 12


def test_an_animation_that_fails_leaves_no_file(tmp_path):
    from easyfoam.movie import Movie

    with pytest.raises(RuntimeError), Movie(tmp_path / "run.gif") as film:
        film.add(next(_frames(1)))
        raise RuntimeError("the window was closed")
    assert not (tmp_path / "run.gif").exists()
    with pytest.raises(ValueError, match="nothing to animate"), Movie(tmp_path / "empty.gif"):
        pass
    with pytest.raises(ValueError, match="not as"):
        Movie(tmp_path / "run.avi")


def test_the_frames_of_an_animation_are_picked_from_the_saved_times():
    from easyfoam.movie import chosen_times, seconds

    times = [0.0, 0.1, 0.2, 0.3, 0.4, 0.5, 0.6]
    assert chosen_times(times) == times
    assert chosen_times(times, 0.2, 0.5) == [0.2, 0.3, 0.4, 0.5]
    assert chosen_times(times, every=4) == [0.0, 0.4, 0.6]  # the last one is always shown
    assert seconds(30, 10) == 3.0


# --- formulas from the handbooks --------------------------------------------------------------------------------

FT, CFS = 0.3048, 0.3048**3


def test_the_headwater_under_inlet_control_matches_the_examples_of_hds5():
    from easyfoam import handbook as hb

    box = hb.Barrel(5 * FT, 2 * FT)  # the example on the chart for boxes: 75 cfs through 5 ft x 2 ft, HW/D = 1.90
    assert box.intensity(75 * CFS) == pytest.approx(75 / (10 * 2**0.5), rel=2e-4)  # in the units of the constants
    assert hb.inlet_control(75 * CFS, box) / box.height == pytest.approx(1.90, abs=0.03)
    pipe = hb.Barrel(3.5 * FT, 3.5 * FT, circular=True)  # ... for concrete pipes: 120 cfs through 42 inches, 2.5
    assert hb.inlet_control(120 * CFS, pipe) / pipe.height == pytest.approx(2.5, abs=0.07)
    assert hb.inlet_for(pipe) is hb.PIPE_HEADWALL and hb.inlet_for(box) is hb.BOX_HEADWALL


def test_a_lightly_loaded_inlet_acts_as_a_weir_and_the_two_forms_join():
    import math

    from easyfoam import handbook as hb

    box = hb.Barrel(1.0, 1.0)
    q = 1.0  # m3/s: X = 1.811, well below 3.5
    critical = (q * q / 9.81) ** (1 / 3)
    assert box.critical_depth(q) == pytest.approx(critical) and box.critical_head(q) == pytest.approx(1.5 * critical)
    assert hb.inlet_control(q, box) == pytest.approx(1.5 * critical + 0.061 * 1.811**0.75)
    assert hb.inlet_control(q, box, slope=0.02) == pytest.approx(hb.inlet_control(q, box) - 0.01)
    loads = [hb.inlet_control(x / hb.KU, box) for x in (3.4, 3.5, 3.75, 4.0, 4.1)]
    assert loads == sorted(loads) and loads[3] == pytest.approx(0.04 * 16 + 0.80)  # no step between the two forms
    assert loads[2] == pytest.approx(0.5 * (loads[1] + loads[3]))
    pipe = hb.Barrel(1.0, 1.0, circular=True)
    depth = pipe.critical_depth(0.8)
    area, top, wetted = pipe.section(depth)
    assert 0.8**2 * top == pytest.approx(9.81 * area**3, rel=1e-6)  # the Froude number is one there
    assert pipe.area == pytest.approx(math.pi / 4) and pipe.hydraulic_radius == pytest.approx(0.25)
    assert pipe.section(0.5) == pytest.approx((math.pi / 8, 1.0, math.pi / 2)) and wetted > 0
    assert pipe.critical_depth(50.0) == 1.0 and box.critical_depth(50.0) == 1.0  # more than it passes with a free surface


def test_outlet_control_adds_the_losses_of_the_barrel_to_the_tailwater():
    from easyfoam import handbook as hb

    box = hb.Barrel(1.0, 1.0)
    speed, radius = 2.0, 0.25
    losses = 1.5 * speed**2 / 19.62 + 0.012**2 * 30 * speed**2 / radius ** (4 / 3)
    assert hb.outlet_control(2.0, box, 30.0, tailwater=1.4, n=0.012) == pytest.approx(1.4 + losses)
    low = hb.outlet_control(2.0, box, 30.0, tailwater=0.2, n=0.012)  # a low tailwater: (dc + D)/2 counts instead
    assert low == pytest.approx(0.5 * (box.critical_depth(2.0) + 1.0) + losses)
    drowned = hb.headwater(2.0, box, 30.0, tailwater=1.4, n=0.012)
    assert drowned.control == "outlet" and drowned.depth == drowned.outlet and drowned.submerged
    free = hb.headwater(2.0, box, 3.0, tailwater=0.0)
    assert free.control == "inlet" and free.depth == pytest.approx(hb.inlet_control(2.0, box))
    with pytest.raises(ValueError):
        hb.Barrel(0.0, 1.0)


def test_the_weir_formulas():
    import math

    from easyfoam import handbook as hb

    assert hb.thin_plate_cd(0.1, 0.5) == pytest.approx(0.617)
    assert hb.weir_c(0.617) == pytest.approx(0.617 * 2 / 3 * math.sqrt(19.62)) == pytest.approx(1.822, abs=1e-3)
    assert hb.broad_crest_c() == pytest.approx(1.705, abs=1e-3)
    assert hb.ogee_c(0.1, 0.1, 2.18) == 2.18 and hb.ogee_c(0.05, 0.1, 2.18) == pytest.approx(2.18 * 0.5**0.12)
    assert [hb.crest_kind(h, 0.25) for h in (0.01, 0.05, 0.2, 0.4)] == ["long", "broad", "short", "sharp"]
    assert hb.crest_kind(0.1, 0.0) == "sharp"
    assert hb.velocity_head(1.0, 2.0, 0.5) == pytest.approx(1 / 19.62) and hb.velocity_head(1.0, 0.0, 0.5) == 0.0
    assert hb.jump_loss(0.03, 0.24) == pytest.approx(0.21**3 / (4 * 0.03 * 0.24))
    assert hb.entering_energy(0.03, 6.0) == pytest.approx(0.03 * 19)


# --- more checks in the report ----------------------------------------------------------------------------------


def _rated(project, crest, heads, coefficient, steady=True):
    """Rating points as a run would give them, with the coefficient coming from ``coefficient(head)``."""
    import math

    from easyfoam.hydraulics import RatingPoint

    base = project.mesh.base
    width = base.max[1] - base.min[1]
    points = []
    for head in heads:
        c = coefficient(head)
        points.append(RatingPoint(c * width * head**1.5, crest + head, head, math.nan, c, c / (2 / 3 * math.sqrt(19.62)),
                                  0.0, steady))  # fmt: skip
    return points


def _plate(length):
    from easyfoam.examples import weir

    project = weir("weir")
    project.shapes[0].min[0] = project.shapes[0].max[0] - length
    return project


def test_a_thin_plate_weir_is_rated_against_kindsvater_and_carter():
    from easyfoam import handbook as hb
    from easyfoam import report as rp

    project = _plate(0.01)

    def formula(head):
        return hb.weir_c(hb.thin_plate_cd(head, 0.51))

    checks = rp.rating_checks(project, None, _rated(project, 0.51, [0.05, 0.10, 0.20], formula))
    assert [c.verdict for c in checks] == [rp.OK] * 3
    assert checks[1].what == "Weir coefficient at Q = 0.02879 m³/s" and "Cd = 0.602 + 0.075 h/P = 0.617" in checks[1].theory
    assert "C = 1.82 at h = 0.1 m (+0.0 %)" in checks[1].found and "air below it" in checks[1].note
    high = rp.rating_checks(project, None, _rated(project, 0.51, [0.10], lambda h: 1.08 * formula(h)))
    assert high[0].verdict == rp.LOOK and "+8.0 %" in high[0].found
    assert rp.rating_checks(project, None, _rated(project, 0.51, [0.10], lambda h: 1.2 * formula(h)))[0].verdict == rp.FAIL
    moving = rp.rating_checks(project, None, _rated(project, 0.51, [0.10], formula, steady=False))
    assert moving[0].verdict == rp.LOOK and "hold each discharge longer" in moving[0].note
    assert rp.rating_checks(project, None, []) == [] and rp.rating_checks(project, None, None) == []


def test_a_broad_and_a_short_crest_are_told_apart_by_the_head_on_them():
    from easyfoam import report as rp

    project = _plate(1.0)  # a metre along the flow
    broad = rp.rating_checks(project, None, _rated(project, 0.51, [0.10, 0.30], lambda h: 1.45))
    assert [c.verdict for c in broad] == [rp.OK, rp.OK] and "critical flow on the crest gives 1.705" in broad[0].theory
    assert "total head" in broad[0].note and "% of 1.705" in broad[0].found
    assert rp.rating_checks(project, None, _rated(project, 0.51, [0.2], lambda h: 1.9))[0].verdict == rp.FAIL
    short = rp.rating_checks(_plate(0.25), None, _rated(project, 0.51, [0.15], lambda h: 1.7))
    assert short[0].verdict == rp.INFO and "between C = 1.45 (broad crest) and 1.84 (thin plate)" in short[0].theory
    long_one = rp.rating_checks(_plate(4.0), None, _rated(project, 0.51, [0.1], lambda h: 1.3))
    assert long_one[0].verdict == rp.INFO and "friction along the crest" in long_one[0].theory
    gate = _plate(0.01)
    gate.shapes[0].min[2] = 0.1  # open below: water passes under it
    assert rp.rating_checks(gate, None, _rated(gate, 0.51, [0.1], lambda h: 1.8)) == []
    gate.shapes[0].kind = "cylinder"
    assert rp.rating_checks(gate, None, _rated(gate, 0.51, [0.1], lambda h: 1.8)) == []  # a crest it does not know


def test_an_ogee_crest_is_rated_at_heads_other_than_its_design_head():
    from easyfoam import handbook as hb
    from easyfoam import report as rp
    from easyfoam import structures as sm
    from easyfoam.examples import EXAMPLES
    from easyfoam.hydraulics import RatingPoint, crest_level

    project = EXAMPLES["ogee"]("ogee")
    st = project.shapes[0].structure
    hd, height = sm.value(st, "design_head"), sm.value(st, "height")
    crest = crest_level(project, None)
    assert crest == pytest.approx(st.bed + height, abs=1e-3)
    width = project.mesh.base.max[1] - project.mesh.base.min[1]
    points = []
    for ratio in (0.5, 1.0, 1.3, 2.0):
        total = ratio * hd
        q = hb.ogee_c(total, hd, sm.WES_C) * width * total**1.5
        head = total
        for _ in range(30):  # the gauge reads the level: the total head less the velocity head there
            head = total - hb.velocity_head(q, width, head + height)
        points.append(RatingPoint(q, crest + head, head, q, q / (width * head**1.5), 0.0, 0.0, True))
    checks = rp.rating_checks(project, None, points)
    assert [c.verdict for c in checks] == [rp.OK, rp.OK, rp.OK, rp.INFO]
    assert "C = 2.18 = 2.18·(H/Hd)^0.12 for H/Hd = 1.00" in checks[1].theory and "(+0.0 %)" in checks[1].found
    assert "H/Hd from 0.4 to 1.33" in checks[3].note
    report = rp.build(project, None, rating=points)
    assert sum(c.what.startswith("Weir coefficient") for c in report.checks) == 4


def _along(chainage, level, energy, discharge, bed=0.0):
    import numpy as np

    from easyfoam.hydraulics import LongSection

    x, level, energy = (np.asarray(v, float) for v in (chainage, level, energy))
    ones, zeros = np.ones(x.size), np.zeros(x.size)
    depth = level - bed
    return LongSection(x, x, zeros, zeros + bed, level, depth, depth, ones, ones, discharge * ones, zeros, zeros,
                       zeros + 0.1, depth, energy, energy, ones)  # fmt: skip


def test_the_energy_a_basin_takes_out_is_set_against_belanger():
    import numpy as np

    from easyfoam import handbook as hb
    from easyfoam import report as rp
    from easyfoam import structures as sm
    from easyfoam.examples import EXAMPLES

    project = EXAMPLES["basin"]("basin")
    st = next(s.structure for s in project.shapes if s.structure is not None)
    y1, froude = sm.value(st, "y1"), sm.value(st, "froude")
    design = sm.basin_design(y1, froude, int(sm.value(st, "basin_type")))
    y2, end = design["y2"], st.station + design["length"]
    entering = st.bed + hb.entering_energy(y1, froude)
    x = np.linspace(st.station, end + 1.0, 60)
    inside = x <= end
    level = np.where(inside, st.bed + y1 + (y2 - y1) * (x - st.station) / design["length"], st.bed + y2)
    for share, verdict in ((1.0, rp.OK), (0.8, rp.LOOK), (0.5, rp.FAIL)):
        energy = np.where(inside, entering, entering - share * hb.jump_loss(y1, y2))
        check = next(c for c in rp.hydraulic_checks(project, _along(x, level, energy, design["q"] * st.width, st.bed))
                     if c.what == "Energy taken out in the basin")  # fmt: skip
        assert check.verdict == verdict, share
    assert "Bélanger, Fr1 = 6" in check.theory and "% of the" in check.found and "(-50.0 %)" in check.found


def _culvert(**values):
    from easyfoam.model import Project, Shape, Structure

    project = Project(name="culvert")
    st = Structure(kind="culvert", station=2.0, bed=0.0, y0=0.0, width=0.5, values=dict(values))
    project.shapes.append(Shape("culvert", kind="structure", structure=st))
    return project, st


def test_the_headwater_of_a_culvert_is_set_against_hds5():
    import numpy as np

    from easyfoam import handbook as hb
    from easyfoam import report as rp

    project, st = _culvert(span=0.2, rise=0.15, length=0.6, road=0.6)
    barrel, x = hb.Barrel(0.2, 0.15), np.linspace(0.5, 4.5, 81)

    def checks(discharge, tailwater, factor=1.0):
        need = hb.headwater(discharge, barrel, 0.6, tailwater)
        energy = np.where(x < 2.0, factor * need.depth, tailwater)
        return need, rp.hydraulic_checks(project, _along(x, energy - 0.001, energy, discharge))

    need, (head, control) = checks(0.03, 0.03)
    assert need.control == "inlet" and not need.close and head.verdict == rp.OK and head.what == "Headwater of the culvert (FHWA HDS-5)"
    assert "inlet control (inlet control" in head.theory and "(+0.0 %)" in head.found and "n = 0.01;" in head.note
    assert control.verdict == rp.INFO and control.theory == "inlet control" and "better inlet edge lowers" in control.note
    assert "the inlet is submerged" in control.found
    light, (head, control) = checks(0.012, 0.03)  # a light load: the inlet acts as a weir, and the two are close
    assert light.close and head.verdict == rp.OK and "is not submerged" in control.found
    assert "either may decide" in head.note and "(the other is close)" in control.theory
    need, (head, control) = checks(0.03, 0.35)  # a high tailwater: the barrel and the tailwater decide
    assert need.control == "outlet" and head.verdict == rp.OK and "the inlet is submerged" in control.found
    assert "lower tailwater" in control.note
    assert checks(0.03, 0.03, factor=1.15)[1][0].verdict == rp.LOOK
    assert checks(0.03, 0.03, factor=1.4)[1][0].verdict == rp.FAIL
    over = np.where(x < 2.0, 0.65, 0.1)
    flooded = rp.hydraulic_checks(project, _along(x, over, over, 0.05))
    assert len(flooded) == 1 and flooded[0].verdict == rp.INFO and "the road is overtopped" in flooded[0].found


def test_a_culvert_with_several_pipes_or_a_buried_box():
    import numpy as np

    from easyfoam import handbook as hb
    from easyfoam import report as rp
    from easyfoam.model import Boundary

    x = np.linspace(0.5, 4.5, 81)
    project, _st = _culvert(circular=1, span=0.15, count=2, length=0.6, road=0.6)
    project.boundaries["culvert"] = Boundary(kind="wall", roughness="manning", manning=0.02)
    need = hb.headwater(0.008, hb.Barrel(0.15, 0.15, circular=True), 0.6, 0.02, n=0.02)
    energy = np.where(x < 2.0, need.depth, 0.02)
    head = rp.hydraulic_checks(project, _along(x, energy, energy, 0.016))[0]  # 0.008 m3/s in each of the two
    assert head.verdict == rp.OK and "2 pipe barrels of 0.15 m" in head.note and "n = 0.02;" in head.note
    buried, _st = _culvert(span=0.2, rise=0.2, invert=-0.05, length=0.6, road=0.6)
    need = hb.headwater(0.012, hb.Barrel(0.2, 0.15), 0.6, 0.03)  # what is open above the bed
    energy = np.where(x < 2.0, need.depth, 0.03)
    assert rp.hydraulic_checks(buried, _along(x, energy, energy, 0.012))[0].verdict == rp.OK
    pipe, _st = _culvert(circular=1, span=0.2, invert=-0.05, road=0.6)
    assert rp.hydraulic_checks(pipe, _along(x, energy, energy, 0.012)) == []  # no constants for a buried pipe


# --- scenarios --------------------------------------------------------------------------------------------------


def _weir_run(case, outflow, level, cells=20192, project=None):
    """The files a finished weir run leaves behind: a time folder, checkMesh, the outlet discharge and the gauge."""
    import numpy as np

    from easyfoam.examples import weir

    project = project or weir("weir")
    project.save(case)
    (case / "20").mkdir(exist_ok=True)
    (case / "log.checkMesh").write_text(f"Mesh stats\n    cells:            {cells}\n\nMesh OK.\n\nEnd\n")
    mesh = case / "constant" / "polyMesh"
    mesh.mkdir(parents=True, exist_ok=True)
    (mesh / "boundary").write_text("// the mesh\n")
    times = np.arange(0.5, 20.01, 0.5)
    flow = case / "postProcessing" / "flow_outlet" / "0"
    flow.mkdir(parents=True, exist_ok=True)
    (flow / "surfaceFieldValue.dat").write_text(
        "# Time    sum(phi)\n" + "\n".join(f"{t:g}\t{outflow * min(1.0, t / 5):.6g}" for t in times) + "\n")
    gauge = case / "postProcessing" / "waterLevel" / "0"
    gauge.mkdir(parents=True, exist_ok=True)
    x, y, _z = project.probes[0]
    (gauge / "height.dat").write_text(
        f"# Location 0 : ({x} {y} 0)\n# Time    hB    hL\n"
        + "\n".join(f"{t:g}\t{(level + 0.3) * min(1.0, t / 5):.6g}\t{level * min(1.0, t / 5):.6g}" for t in times) + "\n")
    return project


def test_a_scenario_is_a_project_of_its_own_beside_the_base(tmp_path):
    from easyfoam import scenarios as sc
    from easyfoam.model import Project

    case = tmp_path / "weir"
    project = _weir_run(case, 0.05, 0.63)
    assert [s.name for s in sc.list_scenarios(case)] == ["base"] and sc.scenario_name(case) == "base"
    changed = sc.set_value(project, "boundaries.inlet.flow_rate", "0.08")
    high = sc.create(case, "High flow", changed)
    assert high == case / "scenarios" / "High_flow" and sc.root_of(high) == case and sc.scenario_name(high) == "High_flow"
    made = Project.load(high)
    assert made.name == "weir_High_flow" and made.boundaries["inlet"].flow_rate == 0.08
    assert Project.load(case).boundaries["inlet"].flow_rate == 0.05  # the base is left as it was
    assert (high / "constant" / "polyMesh" / "boundary").is_file() and (high / "log.checkMesh").is_file()
    assert not (high / "20").exists() and not (high / "postProcessing").exists()  # results stay behind
    second = sc.create(high, "no-mesh", with_mesh=False)  # made from a scenario: it goes beside it, not inside
    assert second == case / "scenarios" / "no-mesh" and not (second / "constant" / "polyMesh").exists()
    assert Project.load(second).name == "weir_no_mesh" and Project.load(second).boundaries["inlet"].flow_rate == 0.08
    listed = sc.list_scenarios(second)
    assert [(s.name, s.base, s.has_mesh, s.has_results) for s in listed] == [
        ("base", True, True, True), ("High_flow", False, True, False), ("no-mesh", False, False, False)]  # fmt: skip
    for name, said in (("High flow", "already"), ("base", "of its own"), ("  ", "of its own")):
        with pytest.raises(ValueError, match=said):
            sc.create(case, name)


def test_a_setting_is_changed_by_its_path_in_the_project_file():
    from easyfoam import scenarios as sc
    from easyfoam.examples import weir

    project = weir("weir")
    assert sc.set_value(project, "shapes.weir.max.2", "0.6").shapes[0].max[2] == 0.6
    assert sc.set_value(project, "shapes.0.max", "[2.8, 2, 0.4]").shapes[0].max == [2.8, 2, 0.4]
    assert sc.set_value(project, "physics.turbulence", "kEpsilon").physics.turbulence == "kEpsilon"
    assert sc.set_value(project, "rating.crest", "0.5").rating.crest == 0.5  # was not set: anything goes
    assert sc.set_value(project, "boundaries.inlet.kind", "2").boundaries["inlet"].kind == "2"  # a text stays one
    assert project.shapes[0].max[2] == 0.51  # the project handed in is left alone
    for path, value, said in (
        ("boundaries.inlet.flowrate", "1", "no setting “flowrate”"), ("boundaries.inlet.flow_rate", "fast", "a number"),
        ("shapes.gate.max.2", "1", "one of: weir"), ("shapes.weir.max.3", "1", "no item 3"),
        ("shapes.weir", "1", "parts of its own"), ("run.end_time.x", "1", "has no parts"), ("", "1", "name the setting"),
    ):  # fmt: skip
        with pytest.raises(ValueError, match=said):
            sc.set_value(project, path, value)


def test_what_differs_between_two_set_ups_is_said_in_words():
    from easyfoam import scenarios as sc
    from easyfoam.examples import weir
    from easyfoam.model import Boundary, Shape

    first, second = weir("weir"), weir("another-name")
    assert sc.differences(first, second) == []  # the name is not part of what is modelled
    second.boundaries["inlet"].flow_rate = 0.08
    second.shapes[0].max[2] = 0.6
    second.shapes.append(Shape("baffle", kind="box", min=[3.5, 0, 0], max=[3.6, 0.5, 0.1]))
    second.boundaries["baffle"] = Boundary(kind="wall")
    second.run.end_time = 30.0
    found = {d.what: (d.first, d.second) for d in sc.differences(first, second)}
    assert found["boundaries › inlet › flow rate"] == ("0.05", "0.08")
    assert found["shapes › weir › max"] == ("[2.77, 2, 0.51]", "[2.77, 2, 0.6]")
    assert found["shapes › baffle"] == ("(not there)", "box") and found["run › end time"] == ("20", "30")
    assert found["boundaries › baffle"] == ("(not there)", "wall") and len(found) == 5  # a shape is one line, not twenty
    back = {d.what: (d.first, d.second) for d in sc.differences(second, first)}
    assert back["shapes › baffle"] == ("box", "(not there)")


def test_the_key_numbers_of_scenarios_are_set_side_by_side(tmp_path):
    from easyfoam import report as rp
    from easyfoam import scenarios as sc

    case = tmp_path / "weir"
    project = _weir_run(case, 0.05, 0.63)
    high = sc.create(case, "high", sc.set_value(project, "boundaries.inlet.flow_rate", "0.08"))
    _weir_run(high, 0.08, 0.675, project=sc.Project.load(high))
    sc.create(case, "idle")
    cases = [sc.read_case(s.path, s.name) for s in sc.list_scenarios(case)]
    assert [c.name for c in cases] == ["base", "high", "idle"] and cases[2].note == "not run yet"
    numbers = {n.key: n for n in cases[0].numbers}
    assert numbers["cells"].value == 20192 and numbers["reached"].value == 20 and numbers["reached"].unit == "s"
    assert numbers["discharge:outlet"].value == pytest.approx(0.05) and numbers["discharge:outlet"].unit == "m³/s"
    assert numbers["level:1"].label == "Water level at gauge 1"
    assert numbers["level:1"].value == pytest.approx(0.93)  # 0.63 m above the gauge point, which is at 0.3 m
    assert numbers["level:1"].scale == pytest.approx(0.93) and numbers["discharge:outlet"].scale is None  # the depth there
    compared = sc.compare(cases)
    assert compared.header() == ["", "Unit", "base", "high", "Change", "idle", "Change"]
    rows = {row[0]: row for row in compared.table()}
    assert rows["Discharge through outlet"] == ["Discharge through outlet", "m³/s", "0.05", "0.08", "+60.0 %", "—", "—"]
    assert rows["Water level at gauge 1"][2:5] == ["0.93", "0.975", "+0.045 m"]  # a level: so many metres more
    assert next(r for r in compared.rows if r.key == "level:1").change(1) == pytest.approx(0.045 / 0.93)
    assert rows["Cells in the mesh"][2:7] == ["20,192", "20,192", "+0.0 %", "20,192", "+0.0 %"]
    written = compared.write_csv(tmp_path / "compared.csv").read_text(encoding="utf-8-sig").splitlines()
    assert written[0] == "quantity,unit,base,high,idle" and written[3].startswith("Discharge through outlet,m³/s,0.05")
    report = sc.comparison_report(cases)
    page = rp.render_html(report)
    assert "weir: scenarios compared" in page and "high against base" in page and "boundaries › inlet › flow rate" in page
    assert "idle has the same set-up as base." in page and "idle: not run yet." in page and "+60.0 %" in page
    assert "Checked against theory" not in page
    with pytest.raises(ValueError, match="nothing to compare"):
        sc.comparison_report([])


def test_the_long_section_gives_key_numbers_to_compare():
    import numpy as np

    from easyfoam import scenarios as sc

    x = np.linspace(0, 10, 101)
    level = np.where(x < 5, 0.2, 0.6)
    energy = np.where(x < 5, 1.0, 0.65)
    long = _along(x, level, energy, 0.4)
    long.froude[:] = np.where(x < 5, 3.0, 0.4)
    long.velocity[:] = np.where(x < 5, 4.0, 1.0)
    numbers = {n.key: n.value for n in sc._long_numbers(long)}
    assert numbers["long:discharge"] == pytest.approx(0.4) and numbers["long:level-up"] == pytest.approx(0.2)
    assert numbers["long:level-down"] == pytest.approx(0.6) and numbers["long:head-lost"] == pytest.approx(0.35)
    assert numbers["long:froude"] == 3.0 and numbers["long:velocity"] == 4.0
    assert sc._long_numbers(_along(x[:1], level[:1], energy[:1], 0.4)) == []


def test_scenarios_from_the_command_line(tmp_path, capsys):
    from easyfoam import scenarios as sc
    from easyfoam.cli import main

    case = tmp_path / "weir"
    _weir_run(case, 0.05, 0.63)
    assert main(["scenario", str(case), "high", "--set", "boundaries.inlet.flow_rate=0.08", "--set", "run.end_time=30"]) == 0
    said = capsys.readouterr().out
    assert "Created scenario 'high'" in said and "(with the mesh)" in said
    assert "boundaries › inlet › flow rate: 0.05 -> 0.08" in said and "run › end time: 20 -> 30" in said
    _weir_run(case / "scenarios" / "high", 0.08, 0.675, project=sc.Project.load(case / "scenarios" / "high"))
    assert main(["scenario", str(case)]) == 0
    listed = capsys.readouterr().out
    assert "base" in listed and "(this one)" in listed and "high" in listed and "results" in listed
    assert main(["scenario", str(case), "high"]) == 2 and "already" in capsys.readouterr().err
    assert main(["scenario", str(case), "low", "--set", "boundaries.inlet.flow=1"]) == 2
    assert "no setting “flow”" in capsys.readouterr().err and not (case / "scenarios" / "low").exists()
    assert main(["scenario", str(case), "--set", "run.end_time=5"]) == 2
    capsys.readouterr()
    out, table = tmp_path / "compared.html", tmp_path / "compared.csv"
    assert main(["compare", str(case), "-o", str(out), "--csv", str(table)]) == 0
    said = capsys.readouterr().out
    assert "high against base: 2 setting(s) differ" in said and "+60.0 %" in said and "Discharge through outlet" in said
    assert "scenarios compared" in out.read_text(encoding="utf-8") and table.read_text(encoding="utf-8-sig").count("\n") >= 4
    other = tmp_path / "other"
    _weir_run(other, 0.05, 0.64, cells=80000)
    assert main(["compare", str(case), str(other)]) == 0  # any projects can be compared, not only scenarios
    said = capsys.readouterr().out
    assert "other against weir: 0 setting(s) differ" in said and "80,000" in said
    assert main(["compare", str(other)]) == 2 and "no scenarios yet" in capsys.readouterr().err


# --- mesh sensitivity -------------------------------------------------------------------------------------------


def test_the_other_meshes_of_a_study_have_the_cells_scaled():
    from easyfoam import meshstudy as ms
    from easyfoam.examples import EXAMPLES

    weir = EXAMPLES["weir"]("weir")
    finer, applied = ms.scaled(weir, 1.5)
    assert finer.mesh.base.cells == [144, 12, 36] and applied == pytest.approx(1.5)
    assert finer.run.delta_t == pytest.approx(0.001 / 1.5) and finer.run.end_time == 20.0  # the same Courant number
    assert finer.run.purge_write == ms.KEEP and weir.mesh.base.cells == [96, 8, 24]  # the project is left alone
    coarser, applied = ms.scaled(weir, 1 / 1.5)
    assert coarser.mesh.base.cells == [64, 5, 16] and applied == pytest.approx((64 / 96 * 5 / 8 * 16 / 24) ** (1 / 3))
    assert coarser.run.delta_t == pytest.approx(0.001 / applied)
    jump = EXAMPLES["jump"]("jump")  # a thin slice: one cell across stays one cell
    assert ms.refined_axes(jump) == [0, 2] and ms.scaled(jump, 2.0)[0].mesh.base.cells == [600, 1, 80]
    pipe = EXAMPLES["pipe"]("pipe")  # a steady run: more iterations on a finer mesh, in whole multiples
    finer, _ = ms.scaled(pipe, 1.5)
    assert (finer.run.end_time, finer.run.write_interval, finer.run.delta_t) == (1000, 1000, 1.0)
    coarser, _ = ms.scaled(pipe, 1 / 1.5)
    assert (coarser.run.end_time, coarser.run.write_interval) == (500, 500) and coarser.mesh.base.cells == [53, 7, 7]
    pipe.mesh.base.cells = [4, 2, 2]
    with pytest.raises(ms.StudyError, match="fewer than two cells"):
        ms.scaled(pipe, 0.4)
    pipe.mesh.base.cells = [1, 1, 1]
    with pytest.raises(ms.StudyError, match="nothing to refine"):
        ms.scaled(pipe, 2.0)


def test_a_channel_is_refined_by_its_cell_size():
    from easyfoam import channel
    from easyfoam import meshstudy as ms
    from easyfoam.examples import EXAMPLES
    from easyfoam.model import Channel

    project = EXAMPLES["empty"]("reach")
    channel.use_channel(project, Channel(cell_size=0.2))
    finer, applied = ms.scaled(project, 2.0)
    assert finer.channel.cell_size == pytest.approx(0.1) and applied == 2.0 and project.channel.cell_size == 0.2


def test_a_study_is_planned_from_coarse_to_fine():
    from easyfoam import meshstudy as ms
    from easyfoam.examples import EXAMPLES

    weir = EXAMPLES["weir"]("weir")
    levels = ms.plan(weir)
    assert [(lv.name, lv.step) for lv in levels] == [("coarsest", -2), ("coarse", -1), ("this mesh", 0)]
    assert levels[2].refinement == 1.0 and levels[1].refinement == pytest.approx(0.6526, abs=1e-3)
    assert [lv.name for lv in ms.plan(weir, "both")] == ["coarse", "this mesh", "fine"]
    assert [lv.name for lv in ms.plan(weir, "finer", 2.0)] == ["this mesh", "fine", "finest"]
    assert [lv.refinement for lv in ms.plan(weir, "finer", 2.0)] == [1.0, 2.0, 4.0]
    assert [lv.name for lv in ms.plan(weir, "one")] == ["coarse", "this mesh"]
    assert ms.work(weir, ms.plan(weir, "finer", 2.0)[1]) == pytest.approx(16.0)  # 8 times the cells, twice the steps
    pipe = EXAMPLES["pipe"]("pipe")
    assert ms.work(pipe, ms.plan(pipe, "finer", 2.0)[1]) == pytest.approx(16.0)
    assert ms.work(pipe, ms.plan(pipe, "one", 2.0)[0]) == pytest.approx(0.125)  # no fewer iterations on a coarser one
    for kind, ratio, said in (("finest", 1.5, "no plan"), ("both", 1.1, "between 1.3 and 2"), ("both", 3.0, "between")):
        with pytest.raises(ms.StudyError, match=said):
            ms.plan(weir, kind, ratio)


def _levels(values, refinements=(1 / 2.25, 1 / 1.5, 1.0), steps=(-2, -1, 0), key="head", label="Head", unit="m"):
    from easyfoam import meshstudy as ms
    from easyfoam.scenarios import KeyNumber

    return [ms.Level(ms.NAMES[step], step, r, cells=round(10000 * r**2),
                     numbers=[] if v is None else [KeyNumber(key, label, unit, v)])
            for v, r, step in zip(values, refinements, steps)]  # fmt: skip


def _one(values, **kw):
    from easyfoam import meshstudy as ms
    from easyfoam.scenarios import KeyNumber

    return ms.sensitivity(KeyNumber("head", "Head", "m", 0.0), _levels(values, **kw))


def test_three_meshes_give_an_order_and_an_uncertainty():
    from easyfoam import meshstudy as ms

    exact = lambda h, c=0.01, p=2.0: 1.0 + c * h**p  # noqa: E731 - a value that nears 1 as the cells get smaller
    row = _one([exact(2.25), exact(1.5), exact(1.0)])
    assert row.behaviour == "converging" and row.order == pytest.approx(2.0) and row.extrapolated == pytest.approx(1.0)
    assert row.change == pytest.approx((1.01 - 1.0225) / 1.01) and row.uncertainty == pytest.approx(1.25 * 0.01 / 1.01)
    assert row.verdict == ms.OK and row.note == ""
    row = _one([exact(3.0), exact(1.5), exact(1.0)], refinements=(1 / 3, 1 / 1.5, 1.0))  # two ratios: by iteration
    assert row.order == pytest.approx(2.0, abs=1e-6) and row.extrapolated == pytest.approx(1.0, abs=1e-8)
    assert ms.observed_order(0.0125, 0.0675, 1.5, 2.0) == pytest.approx(2.0, abs=1e-6)
    first = _one([exact(2.25, 0.02, 1.0), exact(1.5, 0.02, 1.0), exact(1.0, 0.02, 1.0)])
    assert first.order == pytest.approx(1.0) and first.uncertainty == pytest.approx(1.25 * 0.02 / 1.02)
    assert first.verdict == ms.LOOK  # 2.5 %
    steep = _one([exact(2.25, 0.05, 4.0), exact(1.5, 0.05, 4.0), exact(1.0, 0.05, 4.0)])
    assert steep.order == pytest.approx(4.0) and "taken as 2" in steep.note  # more than the schemes can give
    assert steep.extrapolated == pytest.approx(1.05 - (exact(1.5, 0.05, 4.0) - 1.05) / 1.25)
    far = _one([exact(2.25, 0.2), exact(1.5, 0.2), exact(1.0, 0.2)])
    assert far.verdict == ms.FAIL and far.uncertainty == pytest.approx(1.25 * 0.2 / 1.2)
    # the project's mesh in the middle, or the coarsest: the uncertainty is that of its own value
    middle = _one([exact(1.5), exact(1.0), exact(1 / 1.5)], refinements=(1 / 1.5, 1.0, 1.5), steps=(-1, 0, 1))
    assert middle.extrapolated == pytest.approx(1.0) and middle.uncertainty == pytest.approx(1.25 * 0.01 / 1.01)
    coarsest = _one([exact(1.0), exact(1 / 1.5), exact(1 / 2.25)], refinements=(1.0, 1.5, 2.25), steps=(0, 1, 2))
    assert coarsest.uncertainty == pytest.approx(1.25 * 0.01 / 1.01) and coarsest.order == pytest.approx(2.0)


def test_numbers_that_do_not_settle_are_said_to():
    from easyfoam import meshstudy as ms

    slow = _one([1.0, 1.02, 1.036])  # the change hardly shrinks: an order far below what the schemes give
    assert slow.order == pytest.approx(0.55, abs=0.03) and slow.note == ""
    slower = _one([1.0, 1.02, 1.038])
    assert slower.order < 0.5 and "hardly shrinks from mesh to mesh" in slower.note and "cautious" in slower.note
    wavy = _one([1.0, 1.04, 1.01])
    assert wavy.behaviour == "oscillating" and wavy.order is None and wavy.uncertainty == pytest.approx(0.04 / 1.01)
    assert wavy.verdict == ms.LOOK and "up and down" in wavy.note
    apart = _one([1.0, 1.01, 1.05])
    assert apart.behaviour == "diverging" and apart.uncertainty is None and apart.verdict == ms.LOOK
    assert "does not shrink" in apart.note and _one([1.0, 1.01, 1.2]).verdict == ms.FAIL
    still = _one([1.0, 1.0002, 1.0003])
    assert still.behaviour == "unchanged" and still.verdict == ms.OK and still.order is None
    settled = _one([1.2, 1.0, 1.0])
    assert settled.behaviour == "unchanged" and settled.uncertainty == 0 and "the same" in settled.note
    two = _one([None, 1.0, 1.03])
    assert two.behaviour == "two meshes" and two.change == pytest.approx(0.03 / 1.03) and two.verdict == ms.LOOK
    assert two.uncertainty is None and "a third" in two.note and _one([None, 1.0, 1.01]).verdict == ms.OK
    assert _one([None, None, 1.0]).behaviour == "one mesh" and _one([None, None, 1.0]).verdict == ms.INFO
    assert _one([0.1, 0.01, 0.0]).behaviour == "near zero" and _one([0.1, 0.01, 0.0]).verdict == ms.INFO


def test_a_water_level_is_judged_against_the_depth_there(tmp_path):
    from easyfoam import meshstudy as ms
    from easyfoam.scenarios import KeyNumber, Row

    def levels(depth):  # a river at 99.3 m above the datum, 0.3 m deep: a centimetre is a thirtieth of the depth
        return [ms.Level(ms.NAMES[s], s, r, 1000, None, [KeyNumber("level:1", "Water level at gauge 1", "m", v, depth)])
                for s, r, v in ((-1, 1 / 1.5, 99.29), (0, 1.0, 99.30))]  # fmt: skip

    row = ms.sensitivity(levels(0.3)[1].numbers[0], levels(0.3))
    assert row.by_datum and row.change == pytest.approx(0.01 / 0.3) and row.verdict == ms.LOOK
    plain = ms.sensitivity(levels(None)[1].numbers[0], levels(None))
    assert not plain.by_datum and plain.change == pytest.approx(0.01 / 99.3) and plain.verdict == ms.OK  # which is why
    zero = [ms.Level("coarse", -1, 0.5, numbers=[KeyNumber("level:1", "Level", "m", -0.004, 0.2)]),
            ms.Level("this mesh", 0, 1.0, numbers=[KeyNumber("level:1", "Level", "m", 0.0, 0.2)])]  # fmt: skip
    assert ms.sensitivity(zero[1].numbers[0], zero).change == pytest.approx(0.02)  # a level of zero is a level like any
    study = ms.Study(levels(0.3), "one", 1.5)
    assert ms.load(ms.save(tmp_path, study).parents[2]).levels[1].scale("level:1") == 0.3  # kept with the study
    assert "share of the depth there" in ms.report_section(study, ms.Project(name="river")).text[-2]
    risen = Row("level:1", "Water level at gauge 1", "m", (99.30, 99.36), 0.3)
    assert risen.change(1) == pytest.approx(0.2) and risen.change_text(1) == "+0.06 m" and risen.difference(1) == pytest.approx(0.06)
    assert Row("q", "Discharge", "m³/s", (0.05, 0.08)).change_text(1) == "+60.0 %"
    assert Row("q", "Discharge", "m³/s", (0.05, None)).change_text(1) == "—" and risen.change_text(0) == "—"


def _study(tmp_path=None):
    from easyfoam import meshstudy as ms
    from easyfoam.examples import weir
    from easyfoam.scenarios import KeyNumber

    project = weir("weir")
    table = {  # coarsest, coarse, this mesh
        "cells": ("Cells in the mesh", "", (2240, 5040, 11340)),
        "discharge:outlet": ("Discharge through outlet", "m³/s", (0.0502, 0.05005, 0.05001)),
        "level:1": ("Water level at gauge 1", "m", (0.660, 0.668, 0.6716)),
        "long:froude": ("Largest Froude number", "", (3.9, 4.6, 4.3)),
    }
    levels = []
    for i, (step, r) in enumerate(((-2, 1 / 2.25), (-1, 1 / 1.5), (0, 1.0))):
        numbers = [KeyNumber(key, label, unit, float(values[i])) for key, (label, unit, values) in table.items()]
        levels.append(ms.Level(ms.NAMES[step], step, r, table["cells"][2][i], 60.0 * 4**i, numbers))
    return project, ms.Study(levels, "coarser", 1.5, "2026-12-27 10:00", project.to_dict())


def test_a_study_is_tabulated_kept_and_read_again(tmp_path):
    from easyfoam import meshstudy as ms

    project, study = _study()
    assert study.header() == ["", "Unit", "coarsest (2,240 cells)", "coarse (5,040 cells)", "this mesh (11,340 cells)",
                              "Change", "Order", "On a mesh without end", "Uncertainty", ""]  # fmt: skip
    rows = {row[0]: row for row in study.table()}
    assert rows["Cells in the mesh"] == ["Cells in the mesh", "", "2,240", "5,040", "11,340", "—", "—", "—", "—", ""]
    level = rows["Water level at gauge 1"]
    assert level[2:6] == ["0.66", "0.668", "0.6716", "+0.5 %"] and level[6] == "1.97" and level[-1] == "mesh-independent"
    assert float(level[7]) == pytest.approx(0.6745, abs=2e-4) and level[8] == "0.5 %"
    froude = rows["Largest Froude number"]
    assert froude[5] == "-7.0 %" and froude[6] == "—" and froude[8] == "16.3 %" and froude[-1] == "depends on the mesh"
    assert rows["Discharge through outlet"][-1] == "mesh-independent"
    assert study.verdict == ms.FAIL and [r.key for r in study.judged] == ["discharge:outlet", "level:1", "long:froude"]
    said = study.summary()
    assert said == ("Some results depend on the mesh: 2 of 3 key numbers are mesh-independent (within 2%). These depend "
                    "on it: largest Froude number (16.3%). A finer mesh is needed before those are used.")
    case = tmp_path / "weir"
    project.save(case)
    assert ms.load(case) is None and ms.load(None) is None
    path = ms.save(case, study)
    assert path == case / ".easyfoam" / "mesh-study" / "study.json"
    again = ms.load(case)
    assert again.table() == study.table() and again.made == study.made and again.ratio == 1.5 and again.kind == "coarser"
    assert [lv.seconds for lv in again.levels] == [60.0, 240.0, 960.0] and ms.changed_since(again, project) == []
    project.boundaries["inlet"].flow_rate = 0.08
    assert [d.what for d in ms.changed_since(again, project)] == ["boundaries › inlet › flow rate"]
    written = study.write_csv(tmp_path / "study.csv").read_text(encoding="utf-8-sig").splitlines()
    assert written[0].startswith("quantity,unit,\"coarsest (2,240 cells)\"") and written[0].endswith("behaviour,note")
    assert "oscillating" in written[4] and written[3].split(",")[-2] == "converging"
    path.write_text("{ not json")
    assert ms.load(case) is None  # a file that cannot be read is no study


def test_the_report_says_whether_the_mesh_decides(tmp_path):
    from easyfoam import meshstudy as ms
    from easyfoam import report as rp

    project, study = _study()
    case = tmp_path / "weir"
    project.save(case)
    assert "Mesh sensitivity" not in [s.title for s in rp.build(project, case).sections]
    ms.save(case, study)
    built = rp.build(project, case)
    section = built.sections[-1]
    assert section.title == "Mesh sensitivity" and section.tables[0].header == study.header()
    assert "was run on 3 meshes (coarsest (2,240 cells), coarse (5,040 cells), this mesh (11,340 cells))" in section.text[0]
    assert section.text[1] == study.summary() and "Computer time: coarsest 1 min, coarse 4 min, this mesh 16 min." in section.text
    assert any(line.startswith("Largest Froude number: goes up and down") for line in section.text)
    assert "Celik et al., 2008" in section.text[-1]
    check = built.checks[-1]
    assert check.what == "Mesh sensitivity (3 meshes: 2,240 / 5,040 / 11,340 cells)" and check.verdict == rp.FAIL
    assert check.found.startswith("2 of 3 key numbers are mesh-independent (within 2%)")
    page = rp.render_html(built)
    assert "Mesh sensitivity" in page and "depends on the mesh" in page and "On a mesh without end" in page
    study.levels[2].numbers = [n for n in study.levels[2].numbers if n.key != "long:froude"]  # without what goes up and down
    study.levels[1].numbers = [n for n in study.levels[1].numbers if n.key != "long:froude"]
    ms.save(case, study)
    built = rp.build(project, case)
    assert built.checks[-1].verdict == rp.OK and built.sections[-1].text[1].startswith("The results do not depend on the mesh")
    project.run.end_time = 30.0  # the set-up changed after the study
    built = rp.build(project, case)
    assert built.checks[-1].verdict == rp.INFO and "has changed since" in built.checks[-1].found
    assert "The set-up has changed since (run › end time)" in built.sections[-1].text[1]


class _Ran:
    """Stands in for a job of OpenFOAM: leaves behind what a finished mesh or run leaves."""

    made: list = []
    fail_at: tuple | None = None

    def __init__(self, case_dir, runtime, name, steps, on_line=None, on_step=None, parse_step=None):
        self.case_dir, self.name = case_dir, name

    def run(self):
        from easyfoam.foam.logparser import LogParser
        from easyfoam.model import Project
        from easyfoam.pipeline import JobResult
        from tests.test_v14_report import LOG

        _Ran.made.append((self.case_dir.name, self.name))
        if _Ran.fail_at == (self.case_dir.name, self.name):
            return JobResult(False, 1, "snappyHexMesh", False, LogParser())
        project = Project.load(self.case_dir)
        cells = 1
        for n in project.mesh.base.cells:
            cells *= n
        if self.name == "run":  # a water level that nears 0.63 m as the cells get smaller, second order
            h = 96 / project.mesh.base.cells[0]
            _weir_run(self.case_dir, 0.05, 0.63 + 0.004 * h**2, cells, project)
            (self.case_dir / f"log.{project.physics.solver}").write_text(LOG)
        else:
            (self.case_dir / "log.checkMesh").write_text(f"Mesh stats\n    cells:            {cells}\n\nMesh OK.\n")
        return JobResult(True, 0, None, False, LogParser())


def test_the_meshes_of_a_study_are_run_one_after_the_other(tmp_path, monkeypatch):
    from easyfoam import meshstudy as ms
    from easyfoam import pipeline
    from easyfoam.examples import weir
    from easyfoam.model import Project
    from tests.test_v14_report import LOG

    monkeypatch.setattr(pipeline, "Job", _Ran)
    monkeypatch.setattr(pipeline, "prepare_mesh", lambda case, project: [])
    monkeypatch.setattr(pipeline, "prepare_run", lambda case, project, resume=False: [])
    _Ran.made, _Ran.fail_at = [], None
    case = tmp_path / "weir"
    project = weir("weir")
    project.save(case)
    with pytest.raises(ms.StudyError, match="run the project itself first"):
        ms.run(case, project, None)
    _weir_run(case, 0.05, 0.634, 96 * 8 * 24, project)
    (case / "log.interFoam").write_text(LOG)
    said = []
    study = ms.run(case, project, None, on_stage=said.append)
    assert _Ran.made == [("coarsest", "mesh"), ("coarsest", "run"), ("coarse", "mesh"), ("coarse", "run")]
    assert said == ["mesh 1 of 2 (coarsest): meshing", "mesh 1 of 2 (coarsest): running",
                    "mesh 2 of 2 (coarse): meshing", "mesh 2 of 2 (coarse): running"]  # fmt: skip
    coarse = Project.load(case / ".easyfoam" / "mesh-study" / "coarse")
    assert coarse.mesh.base.cells == [64, 5, 16] and coarse.name == "weir_coarse" and coarse.run.purge_write == 8
    assert [lv.cells for lv in study.levels] == [43 * 4 * 11, 64 * 5 * 16, 96 * 8 * 24]
    assert [lv.seconds for lv in study.levels] == [190.25, 190.25, 190.25]
    level = next(row for row in study.rows if row.key == "level:1")
    assert level.behaviour == "converging" and level.verdict == ms.OK and level.extrapolated == pytest.approx(0.93, abs=2e-3)
    assert ms.load(case).table() == study.table()  # kept in the project folder
    # again: what was run with these settings is kept; with another ratio everything is run afresh
    _Ran.made, said = [], []
    ms.run(case, project, None, on_stage=said.append)
    assert _Ran.made == [] and said == ["mesh 1 of 2 (coarsest): run before with these settings, kept",
                                        "mesh 2 of 2 (coarse): run before with these settings, kept"]  # fmt: skip
    ms.run(case, project, None, "one", 2.0)
    assert _Ran.made == [("coarse", "mesh"), ("coarse", "run")]
    assert Project.load(case / ".easyfoam" / "mesh-study" / "coarse").mesh.base.cells == [48, 4, 12]
    _Ran.made, _Ran.fail_at = [], ("coarse", "mesh")
    with pytest.raises(ms.StudyError, match="the coarse mesh failed in step 'snappyHexMesh'"):
        ms.run(case, project, None, "both")
    assert _Ran.made == [("coarse", "mesh")]


def test_a_mesh_study_from_the_command_line(tmp_path, capsys, monkeypatch):
    from easyfoam import cli, pipeline
    from easyfoam import meshstudy as ms
    from easyfoam.examples import weir
    from tests.test_v14_report import LOG

    monkeypatch.setattr(pipeline, "Job", _Ran)
    monkeypatch.setattr(pipeline, "prepare_mesh", lambda case, project: [])
    monkeypatch.setattr(pipeline, "prepare_run", lambda case, project, resume=False: [])
    monkeypatch.setattr(cli, "runtime_for", lambda project: type("Runtime", (), {"label": "v2506"})())
    _Ran.made, _Ran.fail_at = [], None
    case = tmp_path / "weir"
    project = weir("weir")
    project.save(case)
    assert cli.main(["mesh-study", str(case), "--show"]) == 2 and "no mesh study yet" in capsys.readouterr().err
    assert cli.main(["mesh-study", str(case)]) == 2 and "run the project itself first" in capsys.readouterr().err
    _weir_run(case, 0.05, 0.634, 96 * 8 * 24, project)
    (case / "log.interFoam").write_text(LOG)
    assert cli.main(["mesh-study", str(case), "--plan", "one", "--csv", str(tmp_path / "study.csv")]) == 0
    said = capsys.readouterr().out
    assert "coarse: 0.652 times the cells in each direction, about 0.18 times the computer time" in said
    assert "--- mesh 1 of 1 (coarse): meshing ---" in said and "Water level at gauge 1" in said
    assert "two meshes give the change only" in said and "The results do not depend on the mesh" in said
    assert (tmp_path / "study.csv").is_file() and _Ran.made == [("coarse", "mesh"), ("coarse", "run")]
    _Ran.made = []
    assert cli.main(["mesh-study", str(case), "--show"]) == 0 and _Ran.made == []
    assert "Water level at gauge 1" in capsys.readouterr().out
    assert cli.main(["mesh-study", str(case), "--ratio", "3"]) == 2 and "between 1.3 and 2" in capsys.readouterr().err
    assert ms.load(case) is not None


# --- a long run and a computer left alone ---


def test_the_computer_is_kept_awake_while_a_job_runs_and_let_go_after(tmp_path, monkeypatch):
    import sys

    from easyfoam import pipeline
    from easyfoam.runtime import Runtime, Step, keep_awake

    asked = []
    monkeypatch.setattr(pipeline, "keep_awake", lambda on: asked.append(on))
    monkeypatch.setattr(pipeline, "stream_process", lambda *a, **k: asked.append("running") or 1)
    job = pipeline.Job(tmp_path, Runtime("posix", "native", "/opt/openfoam/etc/bashrc"), "run", [Step("simpleFoam", "simpleFoam")])
    assert not job.run().ok and asked == [True, "running", False]

    def breaks(*_a, **_k):
        raise OSError("no such program")

    asked.clear()
    monkeypatch.setattr(pipeline, "stream_process", breaks)
    with pytest.raises(OSError):
        job.run()
    assert asked == [True, False]  # also let go when the job could not even be started
    if sys.platform == "win32":
        assert keep_awake(True) and keep_awake(False)  # the system took the request and took it back
    else:
        assert keep_awake(True) is False
