import uuid
from fastapi.testclient import TestClient

from app.core.config import get_settings
from app.main import app


def _login(client: TestClient, email: str, password: str) -> dict[str, str]:
    r = client.post("/api/auth/login", json={"email": email, "password": password})
    assert r.status_code == 200, r.text
    token = r.json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


def test_auth_required_and_cross_user_isolation():
    settings = get_settings()
    with TestClient(app) as client:
        # Unauthenticated project listing must return 401
        unauth = client.get("/api/projects")
        assert unauth.status_code == 401

        analyst_headers = _login(client, "analyst@geotwin.local", settings.DEV_DEMO_PASSWORD)
        admin_headers = _login(client, "admin@geotwin.local", settings.DEV_DEMO_PASSWORD)

        # Verify health/live, health/ready, and admin-only /api/metrics
        assert client.get("/api/health/live").status_code == 200
        assert client.get("/api/health/ready").status_code == 200
        assert client.get("/api/metrics", headers=analyst_headers).status_code == 403
        m_res = client.get("/api/metrics", headers=admin_headers)
        assert m_res.status_code == 200
        assert "http" in m_res.json() and "db_pool" in m_res.json()

        # Register a second distinct analyst
        other_email = f"peer-{uuid.uuid4().hex[:8]}@geotwin.local"
        reg = client.post(
            "/api/auth/register",
            json={"email": other_email, "password": "PeerUser!Pass123", "full_name": "Peer Analyst"},
        )
        assert reg.status_code == 201, reg.text
        peer_headers = {"Authorization": f"Bearer {reg.json()['access_token']}"}

        # Analyst creates a private project
        proj = client.post(
            "/api/projects",
            headers=analyst_headers,
            json={"name": "Private Analyst Project"},
        ).json()

        # Peer cannot delete or inspect AOIs of analyst's project (403)
        assert client.get(f"/api/projects/{proj['id']}/aois", headers=peer_headers).status_code == 403
        assert client.delete(f"/api/projects/{proj['id']}", headers=peer_headers).status_code == 403

        # Analyst is forbidden from admin-only ML fine-tuning & evaluation (403)
        ft = client.post("/api/ml/finetune-async", headers=analyst_headers, json={"epochs": 1})
        assert ft.status_code == 403
        ev = client.post("/api/ml/evaluate?model_variant=pretrained&max_samples=4", headers=analyst_headers)
        assert ev.status_code == 403

        # Admin can list analyst project & clean up
        assert client.get(f"/api/projects/{proj['id']}/aois", headers=admin_headers).status_code == 200
        assert client.delete(f"/api/projects/{proj['id']}", headers=analyst_headers).status_code == 200


def test_health_and_project_aoi_crud_roundtrip():
    settings = get_settings()
    with TestClient(app) as client:
        r = client.get("/api/health")
        assert r.status_code == 200
        data = r.json()
        assert data["database"]["status"] == "connected"
        assert data["database"]["database"] == "geospatial_intelligence"

        headers = _login(client, "analyst@geotwin.local", settings.DEV_DEMO_PASSWORD)

        # Validate coordinates endpoint
        vc = client.post(
            "/api/geo/validate-coords?box_radius_m=90",
            headers=headers,
            json={"raw_input": "37.4220, -122.0841"},
        )
        assert vc.status_code == 200
        vc_data = vc.json()
        assert vc_data["valid"] is True
        poly = vc_data["suggested_aoi_polygon"]

        # Create project
        p_res = client.post(
            "/api/projects",
            headers=headers,
            json={"name": "Integration Test Project", "center_lat": 37.422, "center_lon": -122.0841},
        )
        assert p_res.status_code == 200
        proj = p_res.json()

        # Create geographic area in MySQL InnoDB SRID 4326
        a_res = client.post(
            "/api/aois",
            headers=headers,
            json={
                "project_id": proj["id"],
                "name": "Test Boundary",
                "source": "coordinate_box",
                "geometry": poly,
            },
        )
        assert a_res.status_code == 200
        aoi = a_res.json()
        assert aoi["area_sqm"] > 10000

        # Update AOI name & geometry
        u_res = client.patch(f"/api/aois/{aoi['id']}", headers=headers, json={"name": "Updated Boundary"})
        assert u_res.status_code == 200
        assert u_res.json()["name"] == "Updated Boundary"

        # Test MySQL ST_Contains spatial query endpoint
        sp_res = client.get(
            "/api/geo/spatial/nearby-buildings?lat=37.4220&lon=-122.0841&radius_m=500",
            headers=headers,
        )
        assert sp_res.status_code == 200
        assert any(a["id"] == aoi["id"] for a in sp_res.json()["containing_areas"])

        # List AOIs
        list_res = client.get(f"/api/projects/{proj['id']}/aois", headers=headers)
        assert list_res.status_code == 200
        assert len(list_res.json()) == 1

        # Clean up
        del_res = client.delete(f"/api/projects/{proj['id']}", headers=headers)
        assert del_res.status_code == 200


def test_full_live_pipeline_overpass_dinov3s_3d_mysql_persistence():
    settings = get_settings()
    with TestClient(app) as client:
        headers = _login(client, "analyst@geotwin.local", settings.DEV_DEMO_PASSWORD)
        token = headers["Authorization"].split(" ", 1)[1]

        vc = client.post(
            "/api/geo/validate-coords?box_radius_m=80",
            headers=headers,
            json={"raw_input": "37.4220, -122.0841"},
        )
        assert vc.status_code == 200
        poly = vc.json()["suggested_aoi_polygon"]

        proj = client.post(
            "/api/projects",
            headers=headers,
            json={"name": "Full Pipeline Test", "center_lat": 37.422, "center_lon": -122.0841},
        ).json()
        aoi = client.post(
            "/api/aois",
            headers=headers,
            json={
                "project_id": proj["id"],
                "name": "Mountain View Complex",
                "source": "coordinate_box",
                "geometry": poly,
            },
        ).json()

        run_res = client.post(
            f"/api/analysis/{aoi['id']}/run",
            headers=headers,
            json={
                "zoom_level": 19,
                "probability_threshold": 0.4371,
                "model_variant": "pretrained",
                "reconstruction_mode": "lod2_roof_terrain",
                "include_llm_report": True,
            },
        )
        assert run_res.status_code == 200, run_res.text
        run = run_res.json()
        assert run["status"] == "completed"
        assert run["summary_metrics"]["fused_building_count"] >= 1
        assert run["summary_metrics"]["dem_elevation"]["status"] == "ok"
        assert run["imagery"]["georeferencing_verification"]["corner_residual_m"] < 1.0
        assert run["mesh_download_url"] is not None

        # Test PATCH /api/buildings/{building_id} footprint & height edit
        first_bldg = run["reconstruction_3d"]["buildings"][0]
        b_patch = client.patch(
            f"/api/buildings/{first_bldg['id']}",
            headers=headers,
            json={"label": "Edited Building A", "height_m": 14.5, "roof_shape": "gabled"},
        )
        assert b_patch.status_code == 200
        assert b_patch.json()["label"] == "Edited Building A"
        assert b_patch.json()["height_provenance"] == "documented"

        # Verify MySQL ST_Distance_Sphere returns persisted buildings from this run
        sp_res = client.get(
            "/api/geo/spatial/nearby-buildings?lat=37.4220&lon=-122.0841&radius_m=300",
            headers=headers,
        )
        assert sp_res.status_code == 200
        assert len(sp_res.json()["buildings"]) >= 1

        # Verify short-lived scoped ?sig= GLB download works cleanly without long-lived JWT in URL
        assert "sig=" in run["mesh_download_url"]
        mesh_res = client.get(run["mesh_download_url"])
        assert mesh_res.status_code == 200
        assert mesh_res.content[:4] == b"glTF"
        assert len(mesh_res.content) > 100

        # Legacy ?token=<session_jwt> in query string must be rejected with 401
        legacy_reject = client.get(f"/api/analysis/runs/{run['id']}/mesh?token={token}")
        assert legacy_reject.status_code == 401

        # Verify scoped signed report URL + Bearer report download + on-demand /api/files/sign
        rep_signed = client.get(run["report_urls"]["markdown"])
        assert rep_signed.status_code == 200
        assert "hotosm/dinov3s-buildings" in rep_signed.text

        rep_md = client.get(f"/api/analysis/runs/{run['id']}/report?format=markdown", headers=headers)
        assert rep_md.status_code == 200

        sign_res = client.post(
            "/api/files/sign",
            headers=headers,
            json={"scope": "mesh", "resource": run["id"], "base_path": f"/api/analysis/runs/{run['id']}/mesh"},
        )
        assert sign_res.status_code == 200
        assert client.get(sign_res.json()["signed_url"]).status_code == 200

        # Clean up test project
        del_res = client.delete(f"/api/projects/{proj['id']}", headers=headers)
        assert del_res.status_code == 200
