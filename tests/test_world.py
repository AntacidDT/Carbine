"""`carbine.new("World")` — the objects a playable world starts with.

A world is an ordinary node holding a green groundplane, an invisible sky ceiling,
the sky, a spawn point and the sun. The ceiling and the spawn point have one engine
meaning each: weather falls from the ceiling's height, and an entity with no place
of its own appears at the spawn point.
"""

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


def test_a_world_brings_its_default_objects(quiet):
    world = carbine.new("World")

    assert isinstance(world, carbine.Object)
    assert world.kind == "world"
    names = [child.name for child in world.children]
    assert names == ["Groundplane", "Skyceiling", "Sky", "Spawnpoint"]

    ground = next(child for child in world.children if child.name == "Groundplane")
    ceiling = next(child for child in world.children if child.name == "Skyceiling")
    sky = next(child for child in world.children if child.name == "Sky")
    spawn = next(child for child in world.children if child.name == "Spawnpoint")

    assert ground.kind == "groundplane"
    assert ground.collision is True
    assert ground.collisionType == "box"
    assert ground.colorHex == "#458c45"
    assert ceiling.kind == "skyceiling"
    assert ceiling.visible is False
    assert ceiling.position.z == pytest.approx(3000.0)
    assert ceiling.warnIfLow is True
    assert sky.kind == "sky"
    assert spawn.kind == "spawnpoint"


def test_a_lone_groundplane_is_solid_too(quiet):
    ground = carbine.new("groundplane")
    assert ground.collision is True
    assert ground.collisionType == "box"
    # Its top face is the flat floor, not half a meter inside it.
    assert ground.position.z == pytest.approx(-0.5)

    carbine.groundHeight = 6.0
    assert ground.position.z == pytest.approx(5.5)
    carbine.groundHeight = 0.0


def test_the_sky_ceiling_only_moves_up_and_down(quiet, capfd):
    world = carbine.new("World")
    ceiling = next(child for child in world.children if child.name == "Skyceiling")

    ceiling.position = (100.0, -50.0, 900.0)
    assert ceiling.position.x == pytest.approx(0.0)
    assert ceiling.position.y == pytest.approx(0.0)
    assert ceiling.position.z == pytest.approx(900.0)

    capfd.readouterr()
    ceiling.position = (0.0, 0.0, 4.0)
    warning = capfd.readouterr().out
    assert "[WARNING]: Skyceiling is very low." in warning
    assert "skyceiling.warnIfLow = False" in warning

    ceiling.warnIfLow = False
    capfd.readouterr()
    ceiling.position = (0.0, 0.0, 2.0)
    assert capfd.readouterr().out == ""
    assert ceiling.position.z == pytest.approx(2.0)


def test_spawnpoints_decide_where_entities_appear(quiet):
    world = carbine.new("World")
    default = next(child for child in world.children if child.name == "Spawnpoint")
    default.position = (3.0, 4.0, 5.0)

    actor = carbine.spawnEntity()
    assert tuple(actor.position) == pytest.approx((3.0, 4.0, 5.0))
    assert actor.spawnlocation == default

    other = carbine.new("Spawnpoint", name="Back stage")
    other.position = (10.0, 10.0, 2.0)
    actor.spawnlocation = other
    assert tuple(actor.position) == pytest.approx((10.0, 10.0, 2.0))
    assert actor.spawnlocation == other

    actor.spawnlocation = None
    assert actor.spawnlocation is None


def test_an_animation_flows_and_can_be_stopped(quiet):
    box = carbine.new("cube")
    box.animate(position=(20.0, 0.0, 0.0), duration=0.5)

    for _ in range(15):
        carbine.step(1.0 / 60.0)
    middle = box.position.x
    assert 0.0 < middle < 20.0, "the box flowed rather than teleported"

    for _ in range(30):
        carbine.step(1.0 / 60.0)
    assert box.position.x == pytest.approx(20.0, abs=1e-3)

    box.animate(position=(0.0, 0.0, 0.0), duration=0.5)
    carbine.step(1.0 / 60.0)
    stopped = box.position.x
    box.stopAnimation()
    for _ in range(30):
        carbine.step(1.0 / 60.0)
    assert box.position.x == pytest.approx(stopped)


def test_a_ui_element_can_flow_too(quiet):
    panel = carbine.ui.new("square")
    panel.animate(scale=(200.0, 100.0, 1.0), duration=0.5)
    carbine.step(1.0 / 60.0)
    assert panel.scale.x < 200.0
    for _ in range(40):
        carbine.step(1.0 / 60.0)
    assert panel.scale.x == pytest.approx(200.0, abs=1e-3)
