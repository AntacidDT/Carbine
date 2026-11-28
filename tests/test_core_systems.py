"""The optional foundations: clock and actions.

All three sit beside the older raw API rather than replacing it. A script can keep
using `carbine.key`, `carbine.step` and direct calls, or opt into any layer.
"""

import carbine
import pytest


@pytest.fixture(autouse=True)
def reset_systems():
    carbine.actions.clear()
    carbine.clock.mode = "variable"
    carbine.clock.tickRate = 60
    carbine.clock.maxStepsPerFrame = 5
    for key in ("w", "a", "d", "space"):
        carbine.injectKey(key, False)
    yield
    carbine.actions.clear()
    carbine.clock.mode = "variable"
    for key in ("w", "a", "d", "space"):
        carbine.injectKey(key, False)


def test_clock_defaults_and_manual_steps():
    assert carbine.clock.mode == "variable"
    assert carbine.clock.tickRate == pytest.approx(60.0)
    assert carbine.clock.maxStepsPerFrame == 5

    before = carbine.clock.elapsed
    ticks = carbine.clock.tickCount
    carbine.clock.manual()
    assert carbine.clock.mode == "manual"
    carbine.step(0.25)
    assert carbine.clock.elapsed == pytest.approx(before + 0.25, abs=1e-6)
    assert carbine.clock.tickCount >= ticks + 1
    assert carbine.clock.betweenTicks == pytest.approx(0.0)


def test_clock_settings_are_validated():
    with pytest.raises(ValueError, match="variable"):
        carbine.clock.mode = "warp"
    with pytest.raises(ValueError, match="positive"):
        carbine.clock.tickRate = 0
    with pytest.raises(ValueError, match="at least one"):
        carbine.clock.maxStepsPerFrame = 0

    carbine.clock.mode = "fixed"
    assert carbine.clock.mode == "fixed"
    carbine.clock.reset()
    assert carbine.clock.elapsed == pytest.approx(0.0)
    assert carbine.clock.tickCount == 0

    # The old names remain as aliases.
    carbine.clock.fixedStep = 1.0 / 30.0
    assert carbine.clock.tickRate == pytest.approx(30.0)
    carbine.clock.maxCatchUp = 8
    assert carbine.clock.maxStepsPerFrame == 8
    assert carbine.clock.alpha == carbine.clock.betweenTicks


def test_actions_bind_raw_keys_and_axes():
    carbine.actions.bind("jump", ["space", "w"])
    carbine.actions.axis("moveX", "a", "d")
    assert carbine.actions.bindings()["jump"] == ["space", "w"]

    carbine.injectKey("space", True)
    assert carbine.actions.down("jump") is True
    assert carbine.actions.pressed("jump") is True
    assert carbine.actions.buffered("jump", 0.2) is True
    carbine.injectKey("space", False)
    assert carbine.actions.down("jump") is False

    carbine.injectKey("d", True)
    assert carbine.actions.value("moveX") == 1
    carbine.injectKey("d", False)
    carbine.injectKey("a", True)
    assert carbine.actions.value("moveX") == -1
    carbine.injectKey("a", False)
    assert carbine.actions.value("moveX") == 0

    # The raw surface still works beside the mapping layer.
    carbine.injectKey("w", True)
    assert carbine.key("w") is True
    carbine.injectKey("w", False)


def test_actions_can_be_handles():
    crouch = carbine.actions.new("crouch")
    crouch.keybind = "ctrl"
    assert crouch.name == "crouch"
    assert crouch.keybind == "ctrl"
    assert carbine.actions.get("crouch").keybind == "ctrl"

    carbine.injectKey("ctrl", True)
    assert crouch.down() is True
    assert crouch.pressed() is True
    carbine.injectKey("ctrl", False)
    assert crouch.released() is True

    crouch.keybind = ["ctrl", "c"]
    assert crouch.keybind == ["ctrl", "c"]
    assert carbine.actions.remove("crouch") is True
    assert carbine.actions.get("crouch") is None

    for key in ("ctrl", "c"):
        carbine.injectKey(key, False)


def test_actions_contexts_and_bad_names():
    carbine.actions.bind("jump", "space")
    carbine.actions.pushContext("ui")
    carbine.actions.bind("confirm", "enter")
    assert carbine.actions.contexts == ["game", "ui"]
    assert "confirm" in carbine.actions.bindings()

    assert carbine.actions.popContext() == "ui"
    assert "confirm" not in carbine.actions.bindings()
    with pytest.raises(ValueError, match="popped"):
        carbine.actions.popContext()

    with pytest.raises(ValueError, match="key or mouse button"):
        carbine.actions.bind("bad", "f13")

    carbine.actions.clear()
    assert carbine.actions.bindings() == {}
