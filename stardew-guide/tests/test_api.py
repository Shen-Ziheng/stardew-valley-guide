import json
import time
import zipfile
import io

from fastapi.testclient import TestClient

from backend.app.datasets import write_json
from backend.app.main import create_app
from evaluation.reproduce import reproduce

HEADERS = {"X-Stardew-Action": "local-review"}


def isolated_app(tmp_path, indexed_fixture, writes=True):
    source, index, real_engine = indexed_fixture
    # State, reviews and experiments stay isolated from the delivered dataset.
    data = tmp_path / "isolated"
    data.mkdir(exist_ok=True)
    for name in ("corpus.jsonl", "corpus-manifest.json"):
        (data / name).write_bytes((source / name).read_bytes())
    query_file = tmp_path / "queries.json"
    write_json(query_file, [{"id": "q1", "text": "presents for Abigail", "topic": "gifts", "split": "test", "origin": "synthetic automated test fixture"}])
    return create_app(data, index, allow_writes=writes, query_path=query_file)


def test_api_retrieval_errors_and_real_source(indexed_fixture, tmp_path):
    with TestClient(isolated_app(tmp_path, indexed_fixture)) as client:
        assert client.get("/api/health").json()["ready"]
        result = client.get("/api/search", params={"q": "Catfish"}).json()
        assert result["results"][0]["id"] == "test-fish"
        doc = client.get("/api/documents/test-fish").json()
        assert doc["source_url"] == "https://example.invalid/test-fish"
        assert client.get("/api/documents/no-such-document").status_code == 404
        assert client.get("/api/search", params={"q": "x", "method": "fake"}).status_code == 422
        assert client.get("/api/search", params={"q": " "}).status_code == 400
        compare = client.get("/api/compare", params={"q": "presents"}).json()
        assert compare["bm25"]["results"] == []
        assert compare["expanded"]["results"][0]["id"] == "test-villager"


def test_full_review_freeze_real_evaluation_export(indexed_fixture, tmp_path):
    with TestClient(isolated_app(tmp_path, indexed_fixture)) as client:
        assert client.post("/api/evaluations", json={}, headers=HEADERS).status_code == 400
        assert client.post("/api/datasets/starter/freeze", headers=HEADERS).status_code == 400
        pool = client.post("/api/datasets/starter/questions/q1/candidates", headers=HEADERS).json()
        grades = {doc["id"]: 2 if doc["id"] == "test-villager" else 0 for doc in pool["candidates"]}
        body = {"grades": grades, "reviewer": "AUTOMATED TEST FIXTURE ONLY", "human_confirmed": False}
        assert client.post("/api/datasets/starter/questions/q1/review", json=body, headers=HEADERS).status_code == 400
        body["human_confirmed"] = True
        assert client.post("/api/datasets/starter/questions/q1/review", json=body, headers=HEADERS).status_code == 200
        frozen = client.post("/api/datasets/starter/freeze", headers=HEADERS)
        assert frozen.json()["status"] == "frozen"
        assert client.post("/api/datasets/starter/questions/q1/review", json=body, headers=HEADERS).status_code == 400
        run = client.post("/api/evaluations", json={"cutoff": 10, "split": "test"}, headers=HEADERS)
        assert run.status_code == 202
        run_id = run.json()["id"]
        for _ in range(100):
            report = client.get(f"/api/evaluations/{run_id}").json()
            if report["status"] not in ("queued", "running"):
                break
            time.sleep(0.05)
        assert report["status"] == "completed", report
        assert report["methods"]["expanded"]["mrr"] == 1
        assert report["questions"][0]["methods"]["expanded"]["hits"][0] == {
            "id": "test-villager", "title": "Abigail", "source_url": "https://example.invalid/test-villager",
        }
        exported = client.get(f"/api/evaluations/{run_id}/export")
        archive = zipfile.ZipFile(io.BytesIO(exported.content))
        assert set(archive.namelist()) == {"report.json", "dataset.json", "bm25.run", "expanded.run", "qrels.txt"}
        assert json.loads(archive.read("report.json"))["dataset_sha256"] == frozen.json()["dataset_sha256"]
        unpacked = tmp_path / "export"
        unpacked.mkdir()
        for filename in archive.namelist():
            (unpacked / filename).write_bytes(archive.read(filename))
        assert reproduce(unpacked)["expanded"]["mrr"] == 1
        query_path = tmp_path / "queries.json"
        questions = json.loads(query_path.read_text(encoding="utf-8"))
        write_json(query_path, questions * 2)
        version_route = "/api/datasets/starter/new-version"
        assert client.post(version_route, headers=HEADERS).status_code == 400
        assert client.get("/api/datasets").json()[0]["dataset_sha256"] == frozen.json()["dataset_sha256"]
        questions[0]["text"] = "Which gifts does Abigail love?"
        write_json(query_path, questions)
        revised = client.post(version_route, headers=HEADERS).json()
        assert revised["version"] == 2
        assert revised["reviewed_queries"] == 0
        assert revised["queries"][0]["text"] == questions[0]["text"]
        archive_path, = (tmp_path / "isolated" / "annotations").glob("starter-v1-*.json")
        archived = json.loads(archive_path.read_text(encoding="utf-8"))
        assert archived["queries"][0]["text"] == "presents for Abigail"
        assert archived["dataset_sha256"] == frozen.json()["dataset_sha256"]
        assert client.get(f"/api/evaluations/{run_id}").json()["status"] == "completed"


def test_write_guards(indexed_fixture, tmp_path):
    with TestClient(isolated_app(tmp_path, indexed_fixture)) as client:
        assert client.post("/api/datasets/starter/new-version").status_code == 403
        assert client.post("/api/datasets/starter/new-version", headers={**HEADERS, "Origin": "https://untrusted.example"}).status_code == 403
    with TestClient(isolated_app(tmp_path, indexed_fixture, writes=False)) as client:
        assert not client.get("/api/health").json()["writes_enabled"]
        assert client.post("/api/datasets/starter/questions/q1/candidates", headers=HEADERS).status_code == 403


def test_unavailable_returns_503_without_ranker_substitution(tmp_path):
    with TestClient(create_app(tmp_path, tmp_path / "missing")) as client:
        assert client.get("/api/health").json()["ready"] is False
        assert client.get("/api/search", params={"q": "catfish"}).status_code == 503
