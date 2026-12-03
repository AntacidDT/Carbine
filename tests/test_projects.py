"""`carbine.saveProject` / `loadProject` — the scene as a folder you can `ls`.

Each object is a folder. Geometry is a `.glb`, audio is the `.wav`/`.mp3` it came
from, and the engine knobs are `object.ron`. Loading rebuilds the same tree.
"""

import math
import struct
import wave
from pathlib import Path

import carbine
import pytest


@pytest.fixture
def quiet():
    def sweep():
        carbine.destroy("all")
        carbine.player().enabled = False

    sweep()
    yield
    sweep()


@pytest.fixture
def tone(tmp_path):
    path = tmp_path / "tone.wav"
    with wave.open(str(path), "wb") as file:
        file.setnchannels(1)
        file.setsampwidth(2)
        file.setframerate(8_000)
        file.writeframes(
            b"".join(
                struct.pack("<h", int(4_000 * math.sin(2 * math.pi * 440 * i / 8_000)))
                for i in range(800)
            )
        )
    return str(path)


def find(name, node=None):
    node = node or carbine.scene.root
    if node.name == name:
        return node
    for child in node.children:
        found = find(name, child)
        if found:
            return found
    return None


def build(tone_path):
    world = carbine.new("World")
    crate = carbine.new("cube", name="Crate", parent=world)
    crate.position = (3.0, 4.0, 2.0)
    crate.size = (2.0, 2.0, 2.0)
    crate.color = "#4f7fbf"
    crate.collision = True

    ground = carbine.procedural.map(name="Field", size=(32.0, 32.0), relief=3.0, seed="project")
    sound = carbine.new("Sound", name="Tone", parent=world)
    sound.source = tone_path
    sound.volume = 0.3
    sound.looping = True

    label = carbine.ui.new("Text", name="Label")
    label.position = (20.0, 20.0, 0.0)
    label.content = "hello project"
    return world, crate, ground, sound, label


def test_a_project_is_a_folder_of_objects(quiet, tone, tmp_path):
    build(tone)
    out = Path(carbine.saveProject(tmp_path / "MyWorld"))

    assert (out / "project.ron").is_file()
    assert (out / "World" / "object.ron").is_file()
    assert (out / "World" / "Crate" / "object.ron").is_file()
    assert (out / "World" / "Crate" / "geometry.glb").is_file()
    assert (out / "World" / "tone" / "audio.wav").is_file()
    assert (out / "World" / "tone" / "object.ron").is_file()
    assert (out / "Field" / "object.ron").is_file()
    assert (out / "Label" / "object.ron").is_file()

    # Only one sun: the world's copy of the scene sun is not saved as a second light.
    suns = [path for path in out.rglob("object.ron") if path.parent.name == "Sun"]
    assert suns == []


def test_a_project_round_trips(quiet, tone, tmp_path):
    build(tone)
    out = carbine.saveProject(tmp_path / "MyWorld")

    carbine.destroy("all")
    carbine.loadProject(out)

    crate = find("Crate")
    assert crate.kind == "cube"
    assert tuple(crate.position) == pytest.approx((3.0, 4.0, 2.0))
    assert tuple(crate.size) == pytest.approx((2.0, 2.0, 2.0))
    assert crate.colorHex == "#4f7fbf"
    assert crate.collision is True

    field = find("Field")
    assert field.kind == "terrain"
    assert tuple(field.size) == pytest.approx((32.0, 32.0))
    assert field.relief == pytest.approx(3.0)
    assert field.treeCount == 4

    sound = find("Tone")
    assert sound.kind == "sound"
    assert sound.volume == pytest.approx(0.3)
    assert sound.looping is True
    assert Path(sound.source).name == "audio.wav"
    assert Path(sound.source).is_file()

    label = find("Label")
    assert label.kind == "text"
    assert label.content == "hello project"
    assert tuple(label.position) == pytest.approx((20.0, 20.0, 0.0))


def test_saving_again_replaces_the_old_project(quiet, tmp_path):
    carbine.new("cube", name="First")
    first = carbine.saveProject(tmp_path / "P")
    assert (Path(first) / "First").is_dir()

    carbine.destroy("all")
    carbine.new("sphere", name="Second")
    second = carbine.saveProject(tmp_path / "P")
    assert (Path(second) / "Second").is_dir()
    assert not (Path(second) / "First").exists()


def test_a_missing_project_is_refused(quiet, tmp_path):
    with pytest.raises(ValueError, match="project.ron"):
        carbine.loadProject(tmp_path / "nowhere")


def test_link_duplicates_are_not_saved(quiet, tmp_path):
    base = carbine.new("cube", name="Original")
    copies = carbine.linkDuplicate(base, 4)
    out = Path(carbine.saveProject(tmp_path / "Linked"))

    names = sorted(path.parent.name for path in out.rglob("object.ron"))
    assert names == ["Original"]
    assert all(copy is not None for copy in copies)

    carbine.destroy("all")
    carbine.loadProject(out)
    assert carbine.scene.nodeCount == 1
    assert find("Original") is not None
    assert find("Original").kind == "cube"
