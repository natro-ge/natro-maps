import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent / "scripts"))
from build_data import clear_speed  # noqa: E402


@pytest.mark.parametrize("tags,speed", [
    ({"highway": "trunk", "maxspeed": "80"}, 68), ({"highway": "primary"}, 42),
    ({"highway": "primary", "maxspeed": "GE:urban"}, 42), ({"highway": "tertiary"}, 30),
    ({"highway": "tertiary", "maxspeed": "40"}, 26), ({"highway": "residential", "maxspeed": "40"}, None),
    ({"highway": "primary", "maxspeed": "none"}, 42), ({"highway": "motorway"}, 104), ({}, None),
    ({"highway": "trunk", "maxspeed": "80", "maxspeed:practical": "50"}, None)])
def test_clear_speed(tags, speed):
    assert clear_speed(tags) == speed
