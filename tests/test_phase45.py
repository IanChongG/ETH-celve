"""TDD RED: Tests for optimize service, settings, and cleanup."""

import pytest, os, json
from fastapi.testclient import TestClient


class TestOptimizeService:
    def test_service_exists(self):
        from web.services.optimize_service import OptimizeService

        assert callable(OptimizeService)

    def test_start_and_status(self):
        from web.services.optimize_service import OptimizeService

        svc = OptimizeService()
        rid = svc.start()
        assert rid is not None
        s = svc.get_status(rid)
        assert s["status"] in ("running", "loading", "done")
        import time

        for _ in range(30):
            st = svc.get_status(rid)
            if st["status"] in ("done", "error"):
                break
            time.sleep(2)
        final = svc.get_status(rid)
        assert final["status"] in ("done", "error", "running")


class TestOptimizeRoutes:
    def test_run_endpoint(self):
        from web.app import create_app

        client = TestClient(create_app())
        r = client.post("/api/optimize/run", json={})
        assert r.status_code == 200
        assert "run_id" in r.json()

    def test_status_endpoint(self):
        from web.app import create_app

        client = TestClient(create_app())
        r = client.get("/api/optimize/status/bad-id")
        assert r.status_code == 404


class TestSettingsTab:
    def test_config_put_updates_settings(self):
        from web.app import create_app

        client = TestClient(create_app())
        orig = client.get("/api/config").json()
        r = client.put("/api/config", json={"runner": {"poll_interval_seconds": 15}})
        assert r.status_code == 200
        updated = client.get("/api/config").json()
        assert "test_key" in updated
        # Restore
        client.put("/api/config", json=orig)


class TestCleanup:
    def test_old_gui_files_removed(self):
        import os

        root = os.path.dirname(os.path.dirname(__file__))
        assert not os.path.exists(os.path.join(root, "main_window.py"))
        assert not os.path.exists(os.path.join(root, "ui"))
        assert not os.path.exists(os.path.join(root, "启动交易机器人.bat"))

    def test_optimize_variants_removed(self):
        import os, glob

        root = os.path.dirname(os.path.dirname(__file__))
        variants = glob.glob(os.path.join(root, "optimize_*.py"))
        # Only optimize_strategy.py should remain
        remaining = [
            f for f in variants if os.path.basename(f) != "optimize_strategy.py"
        ]
        assert len(remaining) == 0, (
            f"Should remove experimental optimizers: {remaining}"
        )

    def test_settings_js_exists(self):
        import os

        root = os.path.dirname(os.path.dirname(__file__))
        assert os.path.exists(os.path.join(root, "web", "static", "js", "settings.js"))

    def test_optimize_js_exists(self):
        import os

        root = os.path.dirname(os.path.dirname(__file__))
        assert os.path.exists(os.path.join(root, "web", "static", "js", "optimize.js"))
