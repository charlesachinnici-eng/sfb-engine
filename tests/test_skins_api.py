from pathlib import Path

from fastapi.testclient import TestClient

from engine.skin_loader import (
    SKINS_DIR,
    SkinTemplate,
    _load_skin_file,
    delete_custom_skin,
    load_skin_catalog,
    save_custom_skin,
)
from server.main import app


def test_builtin_species_skins_load_and_validate():
    catalog = load_skin_catalog()
    for expected in ("default", "federation", "klingon", "romulan", "gorn", "kzinti", "tholian"):
        builtin_file = SKINS_DIR / f"{expected}.json"
        assert builtin_file.exists(), f"Missing built-in species skin file: {builtin_file}"
        builtin_tpl = _load_skin_file(builtin_file)
        assert builtin_tpl.skin_id == expected
        assert len(builtin_tpl.colors) >= 20

        assert expected in catalog, f"Missing built-in species skin in catalog: {expected}"
        tpl, source = catalog[expected]
        assert source in ("builtin", "custom")
        assert tpl.skin_id == expected
        assert len(tpl.colors) >= 20


def test_custom_skin_save_override_and_delete(tmp_path: Path):
    tpl = SkinTemplate(
        skin_id="hydran_test",
        name="Hydran Kingdom",
        species="Hydran",
        empires=["hydran", "HYD"],
        font="condensed",
        radius=4,
        header_style="bar",
        pattern="hex",
    )
    saved = save_custom_skin(tpl, skins_dir=tmp_path)
    assert saved.exists()

    catalog = load_skin_catalog(skins_dir=tmp_path)
    assert "hydran_test" in catalog
    loaded, source = catalog["hydran_test"]
    assert source == "custom"
    assert loaded.empires == ["HYDRAN", "HYD"]

    assert delete_custom_skin("hydran_test", skins_dir=tmp_path) is True
    assert delete_custom_skin("hydran_test", skins_dir=tmp_path) is False


def test_skins_api_and_ui_routes():
    client = TestClient(app)

    for route in ("/", "/shipbuilder", "/scenariobuilder", "/skinbuilder", "/static/theme.css", "/static/theme.js", "/static/skinbuilder.js"):
        res = client.get(route)
        assert res.status_code == 200, f"Route {route} returned {res.status_code}"

    res = client.get("/api/skins")
    assert res.status_code == 200
    skin_ids = {s["skin_id"] for s in res.json()["skins"]}
    assert {"default", "federation", "klingon", "romulan", "gorn", "kzinti", "tholian"}.issubset(skin_ids)

    res = client.get("/api/skins/klingon")
    assert res.status_code == 200
    assert res.json()["species"] == "Klingon"

    bad = client.post("/api/skins/validate", json={"skin_id": "BAD ID!", "name": "Nope"})
    assert bad.status_code == 200
    assert bad.json()["valid"] is False

    bad_color = client.post(
        "/api/skins/validate",
        json={"skin_id": "orion", "name": "Orion", "colors": {"accent": "not-a-hex"}},
    )
    assert bad_color.status_code == 200
    assert bad_color.json()["valid"] is False

    good = client.post(
        "/api/skins/validate",
        json={"skin_id": "orion_cartel", "name": "Orion Pirates", "species": "Orion", "empires": ["ORION"]},
    )
    assert good.status_code == 200
    assert good.json()["valid"] is True
