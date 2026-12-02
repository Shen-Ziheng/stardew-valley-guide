"""Normal MediaWiki API collection, separate from the pinned snapshot import."""
import argparse
import json
import time
from pathlib import Path
from urllib.parse import quote, urlencode, urlsplit
from urllib.error import HTTPError
import urllib.request

from backend.app.datasets import now, write_json
from backend.app.corpus import sha256_file
from pipeline.download_snapshot import enable_system_trust
from pipeline.prepare import clean_html, WIKI_LICENSE

WIKI_API = "https://stardewvalleywiki.com/mediawiki/api.php"


def collect(endpoint, output: Path, limit=100, titles=None, delay=1.0):
    if limit < 1 or delay < 0:
        raise ValueError("Collection limit must be positive and delay cannot be negative")
    origin = urlsplit(endpoint)
    if origin.scheme not in ("http", "https") or not origin.netloc:
        raise ValueError("A valid HTTP(S) MediaWiki endpoint is required")
    enable_system_trust()
    output.parent.mkdir(parents=True, exist_ok=True)
    report = {"endpoint": endpoint, "started_at": now(), "status": "running", "documents": 0, "errors": [],
              "requested_limit": limit, "requested_titles": titles, "transport": "mediawiki-api"}

    def call(params):
        url = endpoint + "?" + urlencode({"format": "json", "formatversion": 2, "maxlag": 5, **params})
        request = urllib.request.Request(url, headers={
            "Accept": "application/json",
            "User-Agent": "StardewGuideCourseProject/1.0 (non-commercial educational retrieval)",
        })
        with urllib.request.urlopen(request, timeout=45) as response:
            data = json.load(response)
        if "error" in data:
            raise RuntimeError(json.dumps(data["error"]))
        return data

    try:
        pages = []
        if titles:
            pages = [{"title": title} for title in titles]
        else:
            continuation = {}
            while len(pages) < limit:
                data = call({"action": "query", "list": "allpages", "apnamespace": 0,
                             "apfilterredir": "nonredirects", "aplimit": min(500, limit - len(pages)), **continuation})
                pages.extend(data["query"]["allpages"])
                continuation = data.get("continue")
                if not continuation:
                    break
                time.sleep(delay)
        rows = {}
        for page in pages[:limit]:
            data = call({"action": "parse", "page": page["title"], "redirects": 1, "prop": "text|categories|revid"})["parse"]
            body = clean_html(data["text"])
            if not body.strip():
                raise ValueError(f"Wiki article {data['title']} has no text after cleaning")
            identifier = f"wiki-{data['pageid']}"
            aliases = set(rows.get(identifier, {}).get("aliases", []))
            if page["title"] != data["title"]:
                aliases.add(page["title"])
            rows[identifier] = {"id": identifier, "title": data["title"], "text": body,
                         "source_url": f"{origin.scheme}://{origin.netloc}/" + quote(data["title"].replace(" ", "_")),
                         "source_type": "wiki", "source_transport": "mediawiki-api", "categories": [],
                         "api_endpoint": endpoint, "aliases": sorted(aliases),
                         "wiki_categories": [c.get("category", "") for c in data.get("categories", [])],
                         "revision_or_commit": str(data["revid"]), "license": WIKI_LICENSE,
                         "retrieved_at": now(), "game_version": None}
            time.sleep(delay)
        temporary = output.with_suffix(".pending")
        if not rows:
            raise ValueError("The API returned no article documents")
        temporary.write_text("\n".join(json.dumps(rows[key], ensure_ascii=False) for key in sorted(rows)) + "\n", encoding="utf-8")
        fingerprint = sha256_file(temporary)
        temporary.replace(output)
        report.update(status="completed", documents=len(rows), collection_sha256=fingerprint)
    except Exception as error:
        report.update(status="failed", errors=[str(error)])
        if isinstance(error, HTTPError):
            report.update(http_status=error.code, failure_reason="http_error")
            if error.headers and error.headers.get("cf-mitigated", "").strip().lower() == "challenge":
                report["failure_reason"] = "cloudflare_challenge"
                ray_id = error.headers.get("cf-ray")
                if ray_id:
                    report["cf_ray"] = ray_id
        raise
    finally:
        report["finished_at"] = now()
        write_json(output.with_suffix(".manifest.json"), report)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--endpoint", default=WIKI_API)
    parser.add_argument("--output", type=Path, default=Path("data/raw/mediawiki-live.jsonl"))
    parser.add_argument("--limit", type=int, default=100)
    parser.add_argument("--titles", nargs="+")
    args = parser.parse_args()
    collect(args.endpoint, args.output, args.limit, args.titles)
