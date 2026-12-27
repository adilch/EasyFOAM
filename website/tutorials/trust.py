"""Can the numbers be trusted, and what if: a mesh sensitivity study, scenarios side by side, and a film of the run."""

from website.sitegen import Mark, Step, Tutorial
from website.tutorials.common import MESH_BUTTON, RUN_BUTTON, from_example

NAME = "weir-study"
SCENARIO = "high-flow"


def mesh_and_run(d):
    d.create("weir", NAME)
    d.mesh()
    d.run()


def show_surface(d):
    d.go("Results")
    d.results("U", "water")
    d.view("iso")


def read_a_row(d):
    d.run_study()
    table = d.dialog.table
    table.setCurrentCell(d.table_row(table, "Head lost along the channel"), 0)
    table.scrollToTop()
    d.settle(0.3)


def more_water(d):
    d.make_scenario()
    d.go("Boundaries")
    d.boundary("inlet")
    d.set(d.w.boundary_panel.flow_rate, 0.08)


def run_and_compare(d):
    d.run()
    d.open_compare()


def show_tab(index):
    def show(d):
        d.dialog.tabs.setCurrentIndex(index)
        d.settle(0.5)

    return show


def back_to_the_project(d):
    from easyfoam import scenarios as sc

    d.close_dialog()
    d.w.open_scenario(sc.root_of(d.w.case_dir))
    d.settle(0.8)
    show_surface(d)


ROW = "cell(dlg.table, d.table_row(dlg.table, '{}'), {})"
VERDICT = "cell(dlg.table, d.table_row(dlg.table, '{}'), dlg.table.columnCount() - 1)"

TUTORIAL = Tutorial(
    slug="trust",
    title="Can I trust the numbers? A mesh study and scenarios",
    summary="Run the weir on two coarser meshes to see which results depend on the mesh, then keep a second discharge "
    "as a scenario and set the two side by side.",
    minutes=30,
    level="Intermediate",
    topics=["Free surface", "Mesh", "Checked against theory"],
    run_time="two runs of the weir and two short ones for the study: about twenty minutes on four cores.",
    intro="""
A simulation gives its numbers on *a* mesh. Whether they are the numbers of the flow or those of the
mesh, only a second mesh can tell. This tutorial takes the weir of the earlier tutorial and asks the
two questions that come after every first result: **does it change when the mesh changes?** and
**what if the discharge is larger?**

For the first, EasyFOAM runs the same project again on coarser meshes and sets the key numbers side
by side. For the second, it keeps a variant of the project, a *scenario*, beside the original and
compares the two. At the end you save the run as a film.
""",
    learn=[
        "run a mesh sensitivity study and read its table: change, order, uncertainty and verdict",
        "tell the results that can be used from those that need a finer mesh",
        "keep a variant of a project as a scenario, and compare scenarios side by side",
        "play the saved times and save them as a film",
    ],
    steps=[
        *from_example("weir", NAME, "Flow over a weir"),
        Step(
            title="Mesh and run the weir",
            text="""
This is the case of the tutorial [Flow over a weir](weir.html), with nothing changed: a channel 6 m
long, a weir 0.51 m high, and 0.05 m³/s coming in. Generate the mesh, start the run and wait for it
to finish. The outflow settles close to the inflow, and the reservoir at about 0.67 m.
""",
            screen="Run",
            tab="Discharge",
            before=mesh_and_run,
            marks=[
                MESH_BUTTON,
                RUN_BUTTON,
                Mark("tab('Discharge')", "The outflow ends close to 0.05 m³/s.", "top"),
            ],
        ),
        Step(
            title="Ask whether the mesh decides",
            text="""
The result looks right. But the cells are 62.5 mm cubes, half that around the weir, and the water over
the crest is about 160 mm deep: five cells. Would a different mesh give a different head on the weir?

In the **Results** step, press **Mesh sensitivity…** (it is also in the *Simulation* menu).
""",
            screen="Results",
            before=show_surface,
            marks=[Mark("w.results_panel.study_button", "Click **Mesh sensitivity…**.")],
            cover=True,
        ),
        Step(
            title="Choose the other meshes",
            text="""
The study needs the project's own result, which is there, and one or two more meshes.

- **Two coarser meshes** is the quick choice: with 1.5 times fewer cells in each direction, a mesh
  has about a third of the cells and needs longer time steps, so both runs together take a fraction
  of the first one.
- **One coarser and one finer mesh** or **Two finer meshes** test the mesh from the side that matters
  most, and cost several times the first run.
- **One coarser mesh** gives the change only: an order and an uncertainty need three meshes.

Below the choice, EasyFOAM lists the meshes it will make. Leave the ratio at `1.5`: meshes that are
too alike cannot tell a trend from the noise.
""",
            screen="Dialog",
            before=lambda d: d.open_study(),
            marks=[
                Mark("dlg.kind", "**Meshes**: *Two coarser meshes*."),
                Mark("dlg.ratio", "**Cells from mesh to mesh**: `1.5`."),
                Mark("dlg.preview", "The meshes that will be made, and how long their runs take."),
                Mark("dlg.run_button", "Click **Run the study**."),
            ],
            tip="The other meshes are kept inside the project folder. Run the study again after a change and only "
            "what is missing is run.",
        ),
        Step(
            title="Read the table",
            text="""
Each mesh is made and run in turn; the log and the progress bar show where the study is. When it has
finished, the table sets the key numbers of the three meshes side by side:

- **Change**: how far the number moved from the second finest mesh to the finest.
- **Order**: how fast the changes shrink. About 1 to 2 is what the methods of OpenFOAM can give.
- **On a mesh without end**: where the number is heading (Richardson extrapolation).
- **Uncertainty**: 1.25 times the distance of *this* mesh's value from there, the grid convergence
  index that journals ask for.
- **Verdict**: *mesh-independent* below 2 %, *look at it* below 5 %, *depends on the mesh* above.

Here the **water level in the reservoir**, which is what a weir formula needs, moves by about half a
percent and is heading for 0.674 m: it can be used. The thin jet **downstream** is another matter.
It is 40 mm deep, less than one cell, and its depth and the head it has lost go up and down from
mesh to mesh. Click a row to read what is said about it.

*Look at it* also marks a number whose change is small but does not shrink from mesh to mesh, such as
the gauge here. Nothing is wrong with it; the three meshes just do not show where it is heading.
""",
            screen="Dialog",
            before=read_a_row,
            marks=[
                Mark("dlg.summary", "The outcome in a sentence, with the numbers that depend on the mesh by name.", "right"),
                Mark(VERDICT.format("Water level at the upstream end"), "The reservoir level: *mesh-independent*.", "right"),
                Mark(VERDICT.format("Water level at the downstream end"), "The jet downstream: *depends on the mesh*.",
                     "right"),
                Mark("dlg.row_note", "What is said about the row that was clicked.", "right"),
            ],
            tip="A number that depends on the mesh needs smaller cells where it is made: here a refinement region "
            "along the bed downstream of the weir, or more cells in the base mesh. Then run the study again.",
        ),
        Step(
            title="The study in the report",
            text="""
Close the study. The report of the project now carries it: press **Write a report…** and the page
has a section *Mesh sensitivity* with the table, and one line among its checks that says whether the
key numbers depend on the mesh. If you change the set-up afterwards, the report says that the study
is of the earlier one.
""",
            screen="Results",
            before=lambda d: d.close_dialog(),
            marks=[Mark("w.results_panel.report_button", "**Write a report…** (Ctrl+Shift+R).")],
        ),
        Step(
            title="What if more water comes: a scenario",
            text="""
The second question. Open **File > Scenarios > New scenario…** and give the variant a name. A scenario is a
copy of the set-up, kept in the project folder beside the original. With **Take the mesh along**
ticked it starts with the mesh that is there, so nothing has to be meshed again as long as the
geometry stays the same.
""",
            screen="Dialog",
            before=lambda d: d.open_new_scenario(SCENARIO),
            marks=[
                Mark("dlg.name", f"**Name**: `{SCENARIO}`."),
                Mark("dlg.with_mesh", "**Take the mesh along** stays ticked."),
                Mark("dlg.ok", "Click **Make the scenario**."),
            ],
        ),
        Step(
            title="Change what differs, and run",
            text="""
The window now works on the scenario: its name is in the title bar. Change the one thing that
differs, the discharge at the inlet, and press **Run**. The mesh is already there.

*File > Scenarios* also lists the project and its scenarios, and switches between them.
""",
            screen="Boundaries",
            before=more_water,
            marks=[
                Mark("item(w.boundary_panel.patch_list, 'inlet')", "Select **inlet**."),
                Mark("w.boundary_panel.flow_rate", "**Flow rate**: `0.08` m³/s."),
                RUN_BUTTON,
            ],
        ),
        Step(
            title="Side by side",
            text="""
When the run has finished, press **Compare scenarios…** in the Results step (it is also in
*File > Scenarios*).
The table has a column for each scenario and the change from the first beside it: in percent, and for
water levels in metres, since a level's height above the datum says nothing about how large a change
is.

With 1.6 times the discharge the reservoir stands 0.05 m higher: 0.21 m over the crest instead of
0.16 m. A weir formula with a fixed coefficient asks for a little more, 0.16 × 1.6^(2/3) = 0.22 m. That
is as expected for a crest only 0.25 m long: the deeper the water over a short crest, the more easily
it passes.
""",
            screen="Dialog",
            before=run_and_compare,
            marks=[
                Mark("dlg.chosen", "The scenarios to compare."),
                Mark("dlg.reference", "The one the changes are counted from."),
                Mark(ROW.format("Discharge through outlet", 4), "The discharge: about 60 % more.", "right"),
                Mark(ROW.format("Water level at gauge 1", 4), "The reservoir: 0.05 m higher.", "right"),
            ],
        ),
        Step(
            title="What differs in the set-up",
            text="""
The second tab says in words which settings differ between the scenarios. Here it is one line. Weeks
later, this is the tab that tells you what *with-baffles-2* actually was.
""",
            screen="Dialog",
            before=show_tab(1),
            marks=[Mark("dlg.setup", "One setting differs: the flow rate at the inlet.", "centre")],
        ),
        Step(
            title="Along the channel",
            text="""
The third tab draws the long sections of the scenarios over each other: water level, depth,
velocity, Froude number, total head or discharge. With more water the surface is higher all along
the reservoir and over the crest, and the jet below the weir is thicker.

**Save the table…** writes the key numbers as a CSV file for a spreadsheet, and **Write a comparison
report…** makes a page with the settings that differ, the table and this plot.
""",
            screen="Dialog",
            before=show_tab(2),
            marks=[
                Mark("dlg.along", "What to draw along the channel."),
                Mark("dlg.plot", "The two water surfaces over the bed.", "centre"),
                Mark("dlg.csv_button", "**Save the table…**"),
                Mark("dlg.report_button", "**Write a comparison report…**"),
            ],
        ),
        Step(
            title="Play the run",
            text="""
One more way to look at a result. Go back to the project with *File > Scenarios > The project
itself*. In the Results step, **Play** shows the saved times one after the other in the 3D view: the
reservoir rises, the first water goes over the crest and the jet runs down the channel.
""",
            screen="Results",
            before=back_to_the_project,
            marks=[
                Mark("w.results_panel.play_button", "**Play** the saved times."),
                Mark("w.results_panel.animation_button", "**Save animation…** to keep them as a file."),
            ],
        ),
        Step(
            title="Save it as a film",
            text="""
**Save animation…** writes what the 3D view shows, from the view you have chosen, as a video (MP4)
or an animated picture (GIF). Choose the first and the last time, how many pictures a second, and
keep **The same colours in every picture** ticked so that a colour means the same speed throughout.
""",
            screen="Dialog",
            before=lambda d: d.open_animation(),
            marks=[
                Mark("dlg.first", "From the first saved time to the last."),
                Mark("dlg.fps", "Pictures a second.", "right"),
                Mark("dlg.fix_colours", "The same colours in every picture.", "right"),
                Mark("dlg.save", "Click **Save**."),
            ],
            tip="An MP4 needs the small `imageio-ffmpeg` package (`pip install easyfoam[movie]`); a GIF needs "
            "nothing more.",
        ),
    ],
)
