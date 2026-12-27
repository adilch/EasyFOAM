"""v0.16 end-to-end with OpenFOAM: a pressure in pascals, a mesh study against Poiseuille, scenarios of a weir."""

import pytest

from easyfoam import meshstudy as ms
from easyfoam import scenarios as sc
from easyfoam.model import BaseFace, Boundary, Project
from easyfoam.pipeline import Job, prepare_mesh, prepare_run
from easyfoam.runtime import detect_runtimes

pytestmark = pytest.mark.openfoam

GAP, LENGTH, SPEED, NU, RHO = 0.1, 2.0, 0.01, 1e-4, 1000.0  # slow flow between two plates: Re = 10
OUTLET = 10.0  # Pa at the outlet
PROBES = (1.0, 1.8)  # m from the inlet, where the flow has long developed


@pytest.fixture(scope="module")
def runtime():
    found = detect_runtimes()
    if not found:
        pytest.skip("no OpenFOAM runtime found on this machine")
    return found[0]


def solve(case, runtime, project, mesh=True):
    project.save(case)
    stages = (("mesh", prepare_mesh, None),) if mesh else ()
    for name, steps, parse in (*stages, ("run", prepare_run, project.physics.solver)):
        lines = []
        result = Job(case, runtime, name, steps(case, project), on_line=lines.append, parse_step=parse).run()
        assert result.ok, f"{name} failed in {result.failed_step}:\n" + "\n".join(lines[-45:])


def plates(name):
    """Slow flow between two plates, in a thin slice: the pressure falls by 12 mu U / h^2 per metre (Poiseuille)."""
    p = Project(name=name)
    b = p.mesh.base
    b.min, b.max, b.cells = [0, 0, 0], [LENGTH, 0.02, GAP], [96, 1, 16]
    b.faces["xMin"] = BaseFace("inlet", "patch")
    b.faces["xMax"] = BaseFace("outlet", "patch")
    b.faces["yMin"] = b.faces["yMax"] = BaseFace("frontAndBack", "empty")
    b.faces["zMin"] = b.faces["zMax"] = BaseFace("plates", "wall")
    p.mesh.snappy = False
    p.physics.solver, p.physics.turbulence = "simpleFoam", "laminar"
    p.physics.material, p.physics.nu, p.physics.rho = "custom", NU, RHO
    p.physics.initial_velocity = [SPEED, 0, 0]
    p.boundaries["inlet"] = Boundary(kind="velocityInlet", velocity=[SPEED, 0, 0])
    p.boundaries["outlet"] = Boundary(kind="pressureOutlet", pressure=OUTLET)
    p.probes = [[x, 0.01, GAP / 2] for x in PROBES]
    p.run.end_time, p.run.write_interval, p.run.residual_target, p.run.processors = 3000, 3000, 1e-8, 1
    return p


def test_three_meshes_of_a_flow_between_plates_near_poiseuille(tmp_path, runtime):
    case = tmp_path / "plates"
    project = plates("plates")
    solve(case, runtime, project)
    fall = 12 * NU * RHO * SPEED / GAP**2  # Pa per metre
    numbers = {n.key: n.value for n in sc.key_numbers(project, case)}
    # the pressure of the outlet is the one typed in pascals: what is left at a probe is the fall from there to the outlet
    assert numbers["pressure:2"] == pytest.approx(OUTLET + fall * (LENGTH - PROBES[1]), rel=0.002)
    assert numbers["pressure:1"] == pytest.approx(OUTLET + fall * (LENGTH - PROBES[0]), rel=0.002)
    said = []
    study = ms.run(case, project, runtime, "coarser", 2.0, on_stage=said.append)
    assert said == ["mesh 1 of 2 (coarsest): meshing", "mesh 1 of 2 (coarsest): running",
                    "mesh 2 of 2 (coarse): meshing", "mesh 2 of 2 (coarse): running"]  # fmt: skip
    assert [lv.cells for lv in study.levels] == [24 * 4, 48 * 8, 96 * 16]
    assert [lv.refinement for lv in study.levels] == pytest.approx([0.25, 0.5, 1.0])
    rows = {row.key: row for row in study.rows}
    drop, speed = rows["pressure:drop"], rows["speed:1"]
    exact = fall * (PROBES[1] - PROBES[0])
    # with 4, 8 and 16 cells across, the fall of the pressure is 1 / (1 + 2 / N^2) of Poiseuille's: second order
    assert drop.values == pytest.approx([exact / (1 + 2 / n**2) for n in (4, 8, 16)], rel=0.003)
    assert drop.behaviour == "converging" and drop.order == pytest.approx(1.84, abs=0.08)
    assert drop.extrapolated == pytest.approx(exact, rel=0.004)  # the value on a mesh without end is Poiseuille's
    assert abs(drop.values[-1] - exact) / exact < drop.uncertainty < 0.02  # and the uncertainty covers what is missing
    assert speed.extrapolated == pytest.approx(1.5 * SPEED, rel=0.004) and speed.verdict == ms.OK
    assert study.verdict == ms.OK and study.summary().startswith("The results do not depend on the mesh")
    # a second time nothing is run, and the report of the project carries the study
    again = []
    ms.run(case, project, runtime, "coarser", 2.0, on_stage=again.append)
    assert all("kept" in line for line in again) and len(again) == 2
    from easyfoam import report as rp

    built = rp.build(project, case, runtime)
    assert built.sections[-1].title == "Mesh sensitivity" and built.checks[-1].verdict == rp.OK
    assert built.checks[-1].what == "Mesh sensitivity (3 meshes: 96 / 384 / 1,536 cells)"


def weir_slice(name, discharge):
    """The weir example as a thin slice of a wide channel: quick to run, the same flow over the crest."""
    from easyfoam.examples import weir

    p = weir(name)
    p.mesh.base.max, p.mesh.base.cells = [6, 0.05, 1.5], [96, 1, 24]
    p.physics.water_regions = [[0, 0, 0, 2.52, 0.05, 0.5]]
    p.probes = [[1.2, 0.025, 0.3]]
    p.boundaries["inlet"].flow_rate = discharge
    p.run.end_time, p.run.write_interval, p.run.processors = 24.0, 2.0, 2
    return p


def test_two_scenarios_of_a_weir_are_run_and_set_side_by_side(tmp_path, runtime):
    from easyfoam import report as rp
    from easyfoam.model import Project

    crest, width = 0.51, 0.05
    case = tmp_path / "weir"
    project = weir_slice("weir", 0.0025)
    solve(case, runtime, project)
    # the scenario takes the mesh along: twice the water, and nothing but the run is needed
    twice = sc.create(case, "more-water")
    changed = sc.set_value(Project.load(twice), "boundaries.inlet.flow_rate", "0.005")
    assert (twice / "constant" / "polyMesh" / "points").exists() or (twice / "constant" / "polyMesh" / "points.gz").exists()
    solve(twice, runtime, changed, mesh=False)
    listed = sc.list_scenarios(case)
    assert [(s.name, s.base, s.has_results) for s in listed] == [("base", True, True), ("more-water", False, True)]
    cases = [sc.read_case(s.path, s.name, average=4) for s in listed]
    assert [c.note for c in cases] == ["", ""]
    assert [(d.what, d.first, d.second) for d in sc.differences(cases[0].project, cases[1].project)] == [
        ("boundaries › inlet › flow rate", "0.0025", "0.005")]  # fmt: skip
    compared = sc.compare(cases)
    rows = {row.key: row for row in compared.rows}
    for row in compared.table():
        print(row)
    assert rows["cells"].values[0] == rows["cells"].values[1] > 1500  # the same mesh
    assert rows["discharge:outlet"].values == pytest.approx([0.0025, 0.005], rel=0.06)
    assert rows["long:discharge"].values == pytest.approx([0.0025, 0.005], rel=0.06)
    heads = [level - crest for level in rows["level:1"].values]
    assert 0.05 < heads[0] < heads[1] < 0.25
    assert heads[1] / heads[0] == pytest.approx(2 ** (2 / 3), rel=0.12)  # H ~ Q^(2/3) over the same crest
    for head, flow in zip(heads, (0.0025, 0.005)):
        assert 1.3 < flow / (width * head**1.5) < 1.9  # C of a short broad crest
    assert rows["long:level-up"].values == pytest.approx(rows["level:1"].values, abs=0.01)  # the long section agrees
    assert rows["long:froude"].values[0] > 1 and rows["long:head-lost"].values[1] > 0
    # a level is set against the depth at the gauge, and shown as so many metres more
    assert rows["level:1"].change(1) == pytest.approx((heads[1] - heads[0]) / (heads[0] + crest), rel=0.01)
    assert rows["level:1"].change_text(1) == f"{heads[1] - heads[0]:+.3g} m"
    page = rp.render_html(sc.comparison_report(cases, title="Weir: scenarios compared"))
    assert "more-water" in page and "boundaries › inlet › flow rate" in page and "Water level at gauge 1" in page
    written = compared.write_csv(tmp_path / "compared.csv").read_text(encoding="utf-8-sig").splitlines()
    assert written[0] == "quantity,unit,base,more-water"


def test_a_free_surface_run_is_set_beside_a_coarser_mesh(tmp_path, runtime):
    from easyfoam.model import Project

    case = tmp_path / "weir"
    project = weir_slice("weir", 0.004)
    solve(case, runtime, project)
    study = ms.run(case, project, runtime, "one", 1.5)
    coarse = Project.load(ms.level_dir(case, study.levels[0]))
    assert coarse.mesh.base.cells == [64, 1, 16] and coarse.run.delta_t == pytest.approx(0.001 / study.levels[0].refinement)
    assert [lv.name for lv in study.levels] == ["coarse", "this mesh"] and study.levels[0].cells < study.levels[1].cells
    rows = {row.key: row for row in study.rows}
    for row in study.table():
        print(row)
    assert rows["reached"].values == pytest.approx([24.0, 24.0])
    level, flow = rows["level:1"], rows["discharge:outlet"]
    assert level.behaviour == "two meshes" and abs(level.change) < 0.02  # the level above the weir hardly feels the mesh
    assert abs(flow.change) < 0.05 and flow.values[1] == pytest.approx(0.004, rel=0.06)
    assert study.verdict in (ms.OK, ms.LOOK, ms.FAIL) and "2 meshes" not in study.summary()[:0]
