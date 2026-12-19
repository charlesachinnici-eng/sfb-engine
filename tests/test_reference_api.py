from fastapi.testclient import TestClient

from server.main import app


def test_api_reference_returns_weapon_tables_and_dac():
    client = TestClient(app)
    res = client.get("/api/reference")
    assert res.status_code == 200

    data = res.json()
    for key in ("phasers", "heavy_weapons", "seeking_weapons", "dac"):
        assert key in data, f"Missing '{key}' in /api/reference response"
        assert data[key], f"'{key}' payload is empty"

    phasers = data["phasers"]
    for ph_type in ("PH1", "PH2", "PH3", "PH4"):
        assert ph_type in phasers, f"Missing '{ph_type}' in phasers table"
        assert isinstance(phasers[ph_type], list) and len(phasers[ph_type]) > 0