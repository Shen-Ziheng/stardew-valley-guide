"""Build a corpus from Wiki API records or refresh pages from saved browser responses."""
import argparse
import json
from collections import Counter
from datetime import datetime
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlsplit

from backend.app.config import ROOT
from backend.app.corpus import Corpus, sha256_file
from backend.app.datasets import now, write_json
from pipeline.collect_wiki import WIKI_API
from pipeline.prepare import WIKI_LICENSE, clean_html

TOPIC_TERMS = {
    "crops": ("crop", "farming", "fertilizer", "greenhouse", "seeds"),
    "fishing": ("fish", "bait", "tackle", "crab pot"),
    "bundles": ("bundle", "community center", "pantry", "boiler room", "vault"),
    "gifts": ("gift", "friendship", "villager", "birthday"),
}


def publish_corpus(rows, manifest, output_dir):
    if len({doc["id"] for doc in rows}) != len(rows):
        raise ValueError("Duplicate document IDs in the new corpus")
    output_dir.mkdir(parents=True, exist_ok=True)
    temporary = output_dir / "corpus.preparing"
    with temporary.open("w", encoding="utf-8", newline="\n") as target:
        for doc in sorted(rows, key=lambda row: row["id"]):
            target.write(json.dumps(doc, ensure_ascii=False) + "\n")
    manifest["corpus_sha256"] = sha256_file(temporary)
    temporary.replace(output_dir / "corpus.jsonl")
    write_json(output_dir / "corpus-manifest.json", manifest)
    return manifest


def refresh_from_browser(capture: Path, base_dir: Path, output_dir: Path):
    archive = json.loads(capture.read_text(encoding="utf-8-sig"))
    if archive.get("endpoint") != WIKI_API or archive.get("acquisition") != "browser":
        raise ValueError("Expected saved browser responses from the Stardew Valley Wiki API")
    base = Corpus(base_dir)
    rows = dict(base.documents)
    revisions = {}
    endpoint = urlsplit(WIKI_API)
    fingerprint = sha256_file(capture)
    for item in archive["documents"]:
        url = urlsplit(item["url"])
        params = parse_qs(url.query)
        page = item["response"]["parse"]
        identifier = f"wiki-{page['pageid']}"
        if (url._replace(query="").geturl() != WIKI_API or item["httpStatus"] != 200 or
                params.get("action") != ["parse"] or params.get("page") != [item["requestedTitle"]]):
            raise ValueError(f"{identifier} has an invalid API response or request URL")
        previous = rows.get(identifier)
        if identifier in revisions or not previous or previous["source_type"] != "wiki":
            raise ValueError(f"{identifier} must match one existing Wiki document exactly once")
        if type(page["revid"]) is not int or page["revid"] < int(previous["revision_or_commit"]):
            raise ValueError(f"{identifier} has an invalid or older revision")
        retrieved_at = item["retrievedAt"]
        text = clean_html(page["text"])
        if not text.strip() or datetime.fromisoformat(retrieved_at).utcoffset() is None:
            raise ValueError(f"{identifier} is missing article text or a collection timestamp")
        title = page["title"]
        aliases = set(previous["aliases"]) | {previous["title"], item["requestedTitle"]}
        aliases.discard(title)
        permalink = urlencode({"title": title.replace(" ", "_"), "oldid": page["revid"]})
        document = {key: value for key, value in previous.items() if key not in ("snapshot_id", "snapshot_at")}
        document.update(title=title, text=text, aliases=sorted(aliases),
                        source_url=f"{endpoint.scheme}://{endpoint.netloc}/mediawiki/index.php?{permalink}",
                        source_transport="mediawiki-api", source_acquisition="browser",
                        api_endpoint=WIKI_API, api_request=item["url"], browser_capture_sha256=fingerprint,
                        wiki_categories=[category["category"] for category in page["categories"]],
                        revision_or_commit=str(page["revid"]), retrieved_at=retrieved_at)
        rows[identifier] = document
        revisions[identifier] = {"title": title, "revision": page["revid"], "retrieved_at": retrieved_at}
    if not revisions:
        raise ValueError("No Wiki articles were supplied")

    counts = Counter(doc.get("browser_capture_sha256") for doc in rows.values())
    snapshot_count = sum(doc.get("source_transport") == "github-pinned-wiki-snapshot" for doc in rows.values())
    sources = []
    for source in base.sources:
        if source.get("snapshot_id"):
            sources.append({**source, "document_count": snapshot_count})
        elif source.get("browser_capture_sha256") == fingerprint:
            continue
        elif source.get("browser_capture_sha256"):
            count = counts[source["browser_capture_sha256"]]
            if count:
                sources.append({**source, "document_count": count})
        else:
            sources.append(source)
    sources.insert(0, {"name": "Stardew Valley Wiki · official API (browser)",
                       "source_type": "wiki", "url": WIKI_API,
                       "license": WIKI_LICENSE,
                       "document_count": len(revisions), "browser_capture_sha256": fingerprint,
                       "revisions": revisions})
    manifest = {**base.manifest, "created_at": now(), "document_count": len(rows),
                "preprocessing_version": "mediawiki-browser-refresh-1.0.0",
                "base_corpus_sha256": base.sha256, "sources": sources}
    return publish_corpus(list(rows.values()), manifest, output_dir)


def ingest(collection: Path, base_dir: Path, output_dir: Path):
    report = json.loads(collection.with_suffix(".manifest.json").read_text(encoding="utf-8"))
    if report.get("status") != "completed" or report.get("transport") != "mediawiki-api":
        raise ValueError("Only a successfully completed MediaWiki API collection can be ingested")
    if not collection.exists() or sha256_file(collection) != report.get("collection_sha256"):
        raise ValueError("Collection checksum is missing or does not match the data")
    base = Corpus(base_dir)
    github = [doc for doc in base.documents.values() if doc["source_type"] == "github"]
    if not github:
        raise ValueError("A verified base corpus with GitHub structured records is required")
    known = {doc["title"].casefold(): doc["categories"] for doc in base.documents.values()}
    live = []
    for line in collection.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        doc = json.loads(line)
        required = ("id", "title", "text", "source_url", "license", "revision_or_commit", "retrieved_at")
        if any(not doc.get(key) for key in required) or not doc["text"].strip():
            raise ValueError("Live article is missing body text or required provenance")
        if doc.get("source_transport") != "mediawiki-api" or doc.get("api_endpoint") != report["endpoint"]:
            raise ValueError("Document source does not match its collection manifest")
        if doc.get("source_type") != "wiki":
            raise ValueError("The live Wiki collection contains a non-Wiki record")
        terms = " ".join([doc["title"], *doc.get("wiki_categories", [])]).casefold()
        categories = set(known.get(doc["title"].casefold(), []))
        categories.update(topic for topic, keywords in TOPIC_TERMS.items() if any(word in terms for word in keywords))
        doc["categories"] = sorted(categories)
        doc["category_assignment"] = "known-entities-and-live-wiki-category-rules-v1"
        live.append(doc)
    if not live or len(live) != report.get("documents"):
        raise ValueError("Collection document count does not match its manifest")
    rows = live + github
    sources = [{"name": "Stardew Valley Wiki · live MediaWiki collection", "source_type": "wiki",
                "url": report["endpoint"], "license": "CC BY-NC-SA 3.0; page-specific exceptions apply",
                "retrieved_at": report["finished_at"], "status": "completed MediaWiki API collection",
                "document_count": len(live), "collection_sha256": report["collection_sha256"]}]
    sources.extend(source for source in base.sources if source.get("source_type") == "github")
    manifest = {"schema": 1, "created_at": now(), "document_count": len(rows),
                "language": "en", "preprocessing_version": "mediawiki-ingest-1.0.0", "sources": sources,
                "collection": report, "base_corpus_sha256": base.sha256,
                "deduplication": "canonical MediaWiki page IDs; distinct GitHub provenance retained"}
    return publish_corpus(rows, manifest, output_dir)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    source = parser.add_mutually_exclusive_group()
    source.add_argument("--input", type=Path, default=ROOT / "data/raw/mediawiki-live.jsonl")
    source.add_argument("--browser-response", type=Path)
    parser.add_argument("--base-dir", type=Path, default=ROOT / "data")
    parser.add_argument("--output-dir", type=Path, default=ROOT / "data/live")
    args = parser.parse_args()
    if args.browser_response:
        result = refresh_from_browser(args.browser_response, args.base_dir, args.output_dir)
    else:
        result = ingest(args.input, args.base_dir, args.output_dir)
    print(json.dumps({"output_dir": str(args.output_dir), "documents": result["document_count"], "sha256": result["corpus_sha256"]}))
