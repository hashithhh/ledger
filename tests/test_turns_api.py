"""GET /v1/turns/{turn_id}: project-scoped read of a turn, its scores and its jobs."""

from conftest import make_project


def _ingest(client, key, store=True):
    body = {"trace_id": "t", "turns": [{"turn_index": 0, "input": "FAKE q", "output": "FAKE a"}]}
    r = client.post("/v1/traces", json=body, headers={"Authorization": f"Bearer {key}"})
    return r.json()["turn_ids"][0]


def test_get_turn_returns_content_when_stored(api):
    client, key, _, _ = api
    tid = _ingest(client, key)
    r = client.get(f"/v1/turns/{tid}", headers={"Authorization": f"Bearer {key}"})
    assert r.status_code == 200
    t = r.json()
    assert (t["turn_index"], t["content_stored"], t["input"], t["output"]) == (0, True, "FAKE q", "FAKE a")


def test_metadata_only_turn_has_no_content_fields(api):
    client, _, _, db_url = api
    _, key = make_project(db_url, "meta", store_content=False)
    tid = _ingest(client, key)
    t = client.get(f"/v1/turns/{tid}", headers={"Authorization": f"Bearer {key}"}).json()
    assert t["content_stored"] is False and t["input"] is None and t["output"] is None


def test_other_projects_turns_are_404(api):
    client, key, _, db_url = api
    tid = _ingest(client, key)
    _, other = make_project(db_url, "other", store_content=True)
    assert client.get(f"/v1/turns/{tid}", headers={"Authorization": f"Bearer {other}"}).status_code == 404


def test_unknown_or_malformed_turn_is_404(api):
    client, key, _, _ = api
    h = {"Authorization": f"Bearer {key}"}
    assert client.get(f"/v1/turns/{'0' * 64}", headers=h).status_code == 404
    assert client.get("/v1/turns/not-a-turn-id", headers=h).status_code == 404


def test_requires_key(api):
    client, key, _, _ = api
    tid = _ingest(client, key)
    assert client.get(f"/v1/turns/{tid}").status_code == 401
