"""Prebuilt virtual obstacle arenas (indoor_lab, mars_yard) for Virtual Rover."""

from rover_sim.world import ArenaWorld, SceneObject


def build_indoor_lab_arena() -> ArenaWorld:
    """Indoor test arena with person, chair, potted_plant, boxes, and goal beacon."""
    world = ArenaWorld(
        width_m=8.0,
        height_m=8.0,
        spawn_x=1.2,
        spawn_y=4.0,
        spawn_theta=0.0,
    )
    world.objects = [
        # Person standing ahead-left in corridor
        SceneObject(
            kind="person",
            x=3.4,
            y=4.6,
            width=0.45,
            depth=0.35,
            height=1.70,
            color_bgr=(180, 120, 60),
        ),
        # Chair obstacle ahead-right
        SceneObject(
            kind="chair",
            x=3.2,
            y=3.1,
            width=0.50,
            depth=0.50,
            height=0.85,
            color_bgr=(60, 110, 165),
        ),
        # Potted plant further down center-left
        SceneObject(
            kind="potted_plant",
            x=5.0,
            y=4.4,
            width=0.45,
            depth=0.45,
            height=1.10,
            color_bgr=(50, 150, 50),
        ),
        # Wooden/cardboard boxes
        SceneObject(
            kind="box",
            x=4.6,
            y=2.2,
            width=0.60,
            depth=0.60,
            height=0.55,
            color_bgr=(85, 135, 185),
        ),
        SceneObject(
            kind="box",
            x=2.4,
            y=6.0,
            width=0.70,
            depth=0.70,
            height=0.60,
            color_bgr=(90, 140, 190),
        ),
        # Interior partition wall
        SceneObject(
            kind="wall",
            x=6.0,
            y=5.6,
            width=0.25,
            depth=1.80,
            height=1.50,
            color_bgr=(150, 150, 155),
        ),
        # Target goal beacon
        SceneObject(
            kind="beacon",
            x=7.0,
            y=4.0,
            width=0.30,
            depth=0.30,
            height=1.20,
            color_bgr=(40, 220, 40),
            solid=False,
        ),
    ]
    return world


def build_mars_yard_arena() -> ArenaWorld:
    """Mars-yard terrain arena with rocks, craters/crates, and target beacon."""
    world = ArenaWorld(
        width_m=8.0,
        height_m=8.0,
        spawn_x=1.2,
        spawn_y=4.0,
        spawn_theta=0.0,
    )
    world.objects = [
        SceneObject(
            kind="rock",
            x=2.8,
            y=4.4,
            width=0.55,
            depth=0.55,
            height=0.50,
            color_bgr=(70, 90, 140),
        ),
        SceneObject(
            kind="rock",
            x=4.2,
            y=3.2,
            width=0.70,
            depth=0.65,
            height=0.65,
            color_bgr=(65, 85, 130),
        ),
        SceneObject(
            kind="box",
            x=5.2,
            y=5.0,
            width=0.60,
            depth=0.60,
            height=0.55,
            color_bgr=(110, 140, 175),
        ),
        SceneObject(
            kind="rock",
            x=5.8,
            y=2.6,
            width=0.80,
            depth=0.70,
            height=0.70,
            color_bgr=(60, 80, 125),
        ),
        SceneObject(
            kind="beacon",
            x=7.0,
            y=4.0,
            width=0.30,
            depth=0.30,
            height=1.20,
            color_bgr=(40, 220, 40),
            solid=False,
        ),
    ]
    return world


ARENA_BUILDERS = {
    "indoor_lab": build_indoor_lab_arena,
    "mars_yard": build_mars_yard_arena,
}


def get_arena(name: str = "indoor_lab") -> ArenaWorld:
    """Return a fresh ArenaWorld instance by name."""
    builder = ARENA_BUILDERS.get(name, build_indoor_lab_arena)
    return builder()
