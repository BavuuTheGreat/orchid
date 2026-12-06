import base64

import numpy as np
from fastapi.testclient import TestClient

from app import orchid
from app.main import app


def test_scene_payload_shape():
    s = orchid.build_scene()
    raw = base64.b64decode(s["frames"])
    assert len(raw) == len(s["times"]) * s["cols"] * s["rows"] * 3
    assert s["times"] == sorted(s["times"])


def test_story_order():
    # darkness first, then stem only, then bud, then the full flower
    mats = lambda t: set(np.unique(orchid.frame(t)[..., 0]))
    assert mats(1.0) == {orchid.EMPTY}
    assert orchid.STEM in mats(8.0) and orchid.PETAL not in mats(8.0)
    assert orchid.BUD in mats(13.0)
    final = mats(orchid.TIMELINE["final"])
    assert {orchid.PETAL, orchid.LIP, orchid.CALLUS, orchid.COLUMN, orchid.LEAF} <= final
    # the central bud is gone; only the spike's small buds (above the flower) remain
    f = orchid.frame(orchid.TIMELINE["final"])
    assert not (f[int(orchid.FY) - 6 :, :, 0] == orchid.BUD).any()


def test_final_flower_is_roughly_symmetric():
    f = orchid.frame(30.0)
    petal = (f[..., 0] == orchid.PETAL)[:40]
    left, right = petal[:, : orchid.COLS // 2].sum(), petal[:, orchid.COLS // 2 :].sum()
    assert abs(left - right) / (left + right) < 0.08


def test_server_routes():
    c = TestClient(app)
    assert c.get("/").status_code == 200
    assert c.get("/static/orchid.js").status_code == 200
    r = c.get("/api/scene", headers={"Accept-Encoding": "gzip"})
    assert r.status_code == 200 and r.headers.get("content-encoding") == "gzip"
