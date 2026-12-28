"""Install EasyFOAM and OpenFOAM, start the program, find your way."""

from website.sitegen import Mark, Step, Tutorial


def open_sphere(d):
    d.create("sphere", "first-look")
    d.view("iso")


def a_new_computer(d):
    d.show_setup_check()


TUTORIAL = Tutorial(
    slug="getting-started",
    title="Install and first look",
    summary="Set up OpenFOAM and EasyFOAM on your computer, start the program and see how it is laid out.",
    minutes=20,
    level="Beginner",
    topics=["Basics"],
    run_time="none; most of the time goes into downloading OpenFOAM.",
    intro="""
EasyFOAM is a window for [OpenFOAM](https://www.openfoam.com), the free flow solver used across
industry and research. EasyFOAM does not contain OpenFOAM: it drives the ordinary OpenFOAM that you
install yourself, and it leaves an ordinary OpenFOAM case in your project folder. Nothing is locked
in, and there are no limits on the size of a case or the number of processor cores.

So there are two things to install: EasyFOAM itself, and OpenFOAM. EasyFOAM comes first here,
because it then tells you what is still missing and what to type.
""",
    learn=[
        "install and start EasyFOAM",
        "let its set-up check tell you what is missing",
        "install OpenFOAM on Windows (inside WSL) or on Linux",
        "find your way round the window",
    ],
    steps=[
        Step(
            title="What you need",
            text="""
- Windows 10 or 11, or Linux.
- About 3 GB of free disk space for OpenFOAM.
- On Linux only: [Python](https://www.python.org/downloads/) 3.11 or newer. The installer for Windows brings its own.
- Optional: [ParaView](https://www.paraview.org/download/) for films, streamlines and other detailed pictures.
""",
        ),
        Step(
            title="Install EasyFOAM",
            text="""
On **Windows**, download `EasyFOAM-…-setup.exe` from the
[latest release](https://github.com/adilch/EasyFOAM/releases/latest) and run it. It asks for no
administrator rights. Then start **EasyFOAM** from the Start menu.

On **Linux**, download the EasyFOAM source, open a terminal in its folder, and install it into a
private Python environment:

```
python3 -m venv .venv
.venv/bin/python -m pip install -e ".[gui,cad]"
.venv/bin/python -m easyfoam.gui.app
```

The last line starts it.
""",
            tip="The installer is not signed. If Windows says *Windows protected your PC*, click **More info** and then **Run anyway**.",
        ),
        Step(
            title="Let it check the set-up",
            text="""
At its first start EasyFOAM looks for OpenFOAM. On a computer that does not have it yet, the
**set-up check** opens by itself. It lists what is missing, in the order to install it, and for each
thing the commands to type and where to type them. You can open it at any time with
**OpenFOAM › Check the set-up…**.
""",
            screen="Dialog",
            before=a_new_computer,
            marks=[
                Mark("dlg.rows[0].commands", "First, Linux inside Windows. This command goes into PowerShell, opened as administrator.", "centre"),
                Mark("dlg.rows[0].copy", "**Copy** puts the command on the clipboard: paste it with a right-click in PowerShell.", "left"),
                Mark("dlg.rows[1].copy", "Then OpenFOAM. These two go into the Ubuntu window, one after the other.", "left"),
                Mark("dlg.again", "**Check again** when you have done a step. A green tick means it is there.", "top"),
            ],
        ),
        Step(
            title="Install OpenFOAM",
            text="""
These are the commands the set-up check gives you. On **Windows**, OpenFOAM runs inside WSL, the
Linux system that Windows provides. Open PowerShell as administrator (right-click the Start button,
then *Terminal (Admin)*) and install Ubuntu:

```
wsl --install -d Ubuntu-24.04
```

Restart the computer if Windows asks you to. Ubuntu then opens and asks for a user name and a
password of your own choice. Remember the password: the next step asks for it. Then, in the Ubuntu
window (or in a terminal on a Linux computer), install OpenFOAM:

```
curl -s https://dl.openfoam.com/add-debian-repo.sh | sudo bash
sudo apt-get install -y openfoam2506-default
```

That is all: you do not need to start OpenFOAM yourself. Press **Check again**, and EasyFOAM finds it.
""",
            tip="EasyFOAM is tested with OpenFOAM v2506 from openfoam.com. Other recent versions from the same source should work too.",
        ),
        Step(
            title="The start page",
            text="""
Close the set-up check. This is the start page; look at the bottom right corner first.
""",
            screen="Welcome",
            marks=[
                Mark("w.runtime_label", "EasyFOAM has found OpenFOAM. If this says *not found*, click **Check the set-up** beside it.", "left"),
                Mark("w.welcome.example_buttons['sphere']", "Ready-made examples. Each has a tutorial on this site."),
                Mark("w.welcome.new_button", "**New project** starts from nothing."),
                Mark("w.welcome.no_recent", "Projects you have worked on are listed here for quick access.", "left"),
            ],
        ),
        Step(
            title="The window",
            text="""
Open any example to see the working window; the picture shows *Air flow past a sphere*. Every case
is set up in the same six steps, from top to bottom.
""",
            screen="Geometry",
            before=open_sphere,
            cover=True,
            marks=[
                Mark("step('Geometry')", "**The steps.** Geometry, Mesh, Physics, Boundaries, Run, Results. A green tick means a step is ready; an orange mark means something needs your attention."),
                Mark("w.geometry_panel.shape_list", "**The settings** of the step you are on. Hold the mouse over any input for an explanation.", "centre"),
                Mark("w.viewer", "**The 3D view.** Left mouse button turns, right button or wheel zooms, middle button moves. The buttons above it set standard views.", "centre"),
                Mark("tab('Residuals')", "**Plots and log.** Live plots of the run, and the full output of every tool.", "top"),
                Mark("w.mesh_action", "**The toolbar.** *Mesh* (F5) makes the mesh, *Run* (F6) starts the simulation, *Stop* ends it and saves first."),
                Mark("w.next_button", "**Back** and **Next** walk through the steps."),
            ],
        ),
        Step(
            title="What is in a project folder",
            text="""
A project is a folder. EasyFOAM writes one small file of its own into it, and otherwise a normal
OpenFOAM case that any OpenFOAM user can read:

```
my-case/
  easyfoam.json     everything you chose, in one file
  system/ constant/ 0/    the OpenFOAM case, written from your choices
  log.blockMesh ...       the output of every tool that ran
  .easyfoam/mesh.sh       the exact commands that were run
```

Projects are saved automatically as you work. To move one to another computer, copy the folder.
""",
        ),
        Step(
            title="Where to go next",
            text="""
Go on to the [lid-driven cavity](cavity.html). It takes a quarter of an hour, needs no geometry and
teaches the six steps on a case that runs in seconds. The tutorials after it each add one new idea:
flow inside a shape, flow around a body, a free water surface, hydraulic structures, waves, and
shapes that move.
""",
        ),
    ],
)
