"""The review queue (vault 3.5) is served by the API under /ui/, same origin as /v1 (the key never
crosses origins), with a strict Content-Security-Policy. No UI build -> the API still runs."""

from conftest import make_client


def _ui(tmp_path):
    (tmp_path / "assets").mkdir()
    (tmp_path / "index.html").write_text(
        "<!doctype html><title>Ledger review queue</title>", encoding="utf-8"
    )
    (tmp_path / "assets" / "app.js").write_text("console.log('FAKE')", encoding="utf-8")
    return str(tmp_path)


def test_ui_is_served_under_ui_with_a_strict_csp(db_url, tmp_path):
    with make_client(db_url, ui_dir=_ui(tmp_path)) as client:
        page = client.get("/ui/")
        asset = client.get("/ui/assets/app.js")
    assert page.status_code == 200 and "Ledger review queue" in page.text
    csp = page.headers["content-security-policy"]
    assert "default-src 'self'" in csp and "frame-ancestors 'none'" in csp and "unsafe-inline" not in csp
    assert page.headers["x-content-type-options"] == "nosniff"
    assert asset.status_code == 200


def test_without_a_ui_build_the_api_still_runs(db_url, tmp_path):
    with make_client(db_url, ui_dir=str(tmp_path / "missing")) as client:
        assert client.get("/ui/").status_code == 404
        assert client.get("/healthz").status_code == 200


def test_the_ui_needs_no_key_but_the_api_behind_it_does(db_url, tmp_path):
    with make_client(db_url, ui_dir=_ui(tmp_path)) as client:
        assert client.get("/ui/").status_code == 200
        assert client.get("/v1/regressions/pending").status_code == 401
