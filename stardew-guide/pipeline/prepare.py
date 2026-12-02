"""Prepare licensed, traceable text from a verified Wiki release and pinned GitHub data."""
import argparse
import hashlib
import json
import re
import tarfile
import urllib.request
from pathlib import Path
from urllib.parse import quote

import zstandard
from bs4 import BeautifulSoup, NavigableString

from backend.app.datasets import now, write_json
from pipeline.download_snapshot import SHA256, URL, digest, download, enable_system_trust

GITHUB_COMMIT = "028b2966fee9111df26af96fd655d129e1cc0510"
GITHUB_REPO = "https://github.com/chiefpansancolt/stardew-valley-data"
GITHUB_RAW = f"https://raw.githubusercontent.com/chiefpansancolt/stardew-valley-data/{GITHUB_COMMIT}"
SNAPSHOT_COMMIT = "dc492978abd62f07550b91f8357aa3ad8a3d1dca"
WIKI_LICENSE = "CC BY-NC-SA 3.0; individual pages may note exceptions"
ROOT = Path(__file__).resolve().parents[1]
SORT_ATTRIBUTE = re.compile(r"""(?<![\w-])data-sort-value[ \t]*=[ \t]*(?:"[^"\n]*"|'[^'\n]*')(?:[ \t]*>)?""")


def remove_sort_attributes(text):
    stripped = SORT_ATTRIBUTE.sub("", text)
    if stripped == text:
        return text
    lines = (re.sub(r" {2,}", " ", line).strip() for line in stripped.splitlines())
    return "\n".join(line for line in lines if line)


def clean_html(html):
    soup = BeautifulSoup(html, "lxml") if isinstance(html, str) else html
    content = soup.select_one(".mw-parser-output") or soup.select_one("#mw-content-text")
    if content is None:
        raise ValueError("Wiki page has no article body")
    for node in content.select("script, style, .toc, #toc, .navbox, #navbox, .mw-editsection, .noprint, .metadata"):
        node.decompose()
    # Preserve the relationship between row headings and table values.
    for table in reversed(content.find_all("table")):
        rows = []
        for row in table.find_all("tr"):
            if row.find_parent("table") is table:
                cells = [re.sub(r"\s+", " ", cell.get_text(" ", strip=True)) for cell in row.find_all(["th", "td"], recursive=False)]
                if any(cells):
                    rows.append(" | ".join(cells))
        table.replace_with(NavigableString("\n" + "\n".join(rows) + "\n"))
    for node in content.find_all("br"):
        node.replace_with("\n")
    for node in content.find_all(["p", "h1", "h2", "h3", "h4", "li", "dl"]):
        node.insert_before(NavigableString("\n"))
        node.insert_after(NavigableString("\n"))
    text = content.get_text(" ", strip=False)
    lines = [re.sub(r"[\t \r\f\v]+", " ", line).strip() for line in text.split("\n")]
    return remove_sort_attributes("\n".join(line for line in lines if line))


def get_json(url, path):
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8"))
    request = urllib.request.Request(url, headers={"User-Agent": "StardewGuideCourseProject/1.0"})
    with urllib.request.urlopen(request, timeout=60) as response:
        raw = response.read()
    result = json.loads(raw)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(raw)
    return result


def field_text(value):
    if value is None:
        return "not specified"
    if isinstance(value, bool):
        return "yes" if value else "no"
    if isinstance(value, dict):
        return "; ".join(f"{humanize(k)}: {field_text(v)}" for k, v in value.items() if k.lower() not in ("image", "seedimage", "spouseimage"))
    if isinstance(value, list):
        return "; ".join(field_text(item) for item in value) or "none listed"
    return str(value)


def humanize(key):
    return re.sub(r"(?<=[a-z])(?=[A-Z])", " ", key).replace("-", " ").capitalize()


def prepare(data_dir: Path, archive: Path, workers=4):
    enable_system_trust()
    raw_dir = data_dir / "raw"
    raw_dir.mkdir(parents=True, exist_ok=True)
    if not archive.exists():
        download(archive, workers)
    if digest(archive) != SHA256:
        raise ValueError("Wiki archive does not match the pinned release SHA256")
    structured = {kind: get_json(f"{GITHUB_RAW}/data/{kind}.json", raw_dir / f"github-{GITHUB_COMMIT[:12]}-{kind}.json")
                  for kind in ("crops", "fish", "bundles", "villagers", "universal-gifts")}
    source_retrieved_at = now()
    docs, titles, snapshot_manifest = [], {}, None
    with archive.open("rb") as raw:
        with zstandard.ZstdDecompressor().stream_reader(raw) as stream:
            with tarfile.open(fileobj=stream, mode="r|") as tar:
                for member in tar:
                    name = member.name.removeprefix("./")
                    if name == "content/search/en.json":
                        titles = {str(row["id"]): row for row in json.loads(tar.extractfile(member).read())}
                    elif name == "manifest.json":
                        snapshot_manifest = json.loads(tar.extractfile(member).read())
    if not titles or not snapshot_manifest:
        raise ValueError("Verified archive lacks its English search index or manifest")

    names = {"crops": {d["name"].lower() for d in structured["crops"]},
             "fishing": {d["name"].lower() for d in structured["fish"]},
             "bundles": {d["name"].lower() for d in structured["bundles"]},
             "gifts": {d["name"].lower() for d in structured["villagers"]}}

    def categories(title):
        low = title.lower()
        result = [topic for topic, values in names.items() if low in values]
        terms = {"crops": ("crop", "farming", "fertilizer", "greenhouse", "seeds"),
                 "fishing": ("fish", "bait", "tackle", "crab pot"),
                 "bundles": ("bundle", "community center", "pantry", "boiler room", "vault"),
                 "gifts": ("gift", "friendship", "villager", "birthday")}
        for topic, words in terms.items():
            if topic not in result and any(word in low for word in words):
                result.append(topic)
        return result

    print(f"Cleaning {len(titles)} English Wiki article bodies…", flush=True)
    skipped = []
    canonical_docs = {}
    title_lookup = {row["title"].casefold(): row for row in titles.values()}
    with archive.open("rb") as raw:
        with zstandard.ZstdDecompressor().stream_reader(raw) as stream:
            with tarfile.open(fileobj=stream, mode="r|") as tar:
                for member in tar:
                    match = re.fullmatch(r"(?:\./)?content/en/pages/(\d+)\.html", member.name)
                    if not match or match[1] not in titles:
                        continue
                    item = titles[match[1]]
                    if item["title"].startswith("Modding:") or item["title"].startswith("Modding/"):
                        skipped.append({"title": item["title"], "reason": "Modding documentation outside gameplay scope"})
                        continue
                    soup = BeautifulSoup(tar.extractfile(member).read().decode("utf-8"), "lxml")
                    heading = soup.select_one("#firstHeading")
                    canonical_title = heading.get_text(" ", strip=True) if heading else item["title"]
                    canonical = title_lookup.get(canonical_title.casefold(), item)
                    if canonical_title in canonical_docs:
                        if item["title"] != canonical_title:
                            canonical_docs[canonical_title]["aliases"].append(item["title"])
                        skipped.append({"title": item["title"], "reason": "Redirect or duplicate canonical article", "canonical_title": canonical_title})
                        continue
                    text = clean_html(soup)
                    if not text.strip():
                        skipped.append({"title": item["title"], "reason": "Empty article body"})
                        continue
                    doc = {"id": f"wiki-{canonical['id']}", "title": canonical_title, "text": text,
                                 "aliases": [item["title"]] if item["title"] != canonical_title else [],
                                 "source_url": "https://stardewvalleywiki.com/" + quote(canonical_title.replace(" ", "_"), safe="()'"),
                                 "source_type": "wiki", "source_transport": "github-pinned-wiki-snapshot",
                                 "categories": categories(canonical_title), "category_assignment": "derived-title-and-structured-entity-rules-v1",
                                 "license": WIKI_LICENSE, "revision_or_commit": str(canonical["revision"]),
                                 "retrieved_at": source_retrieved_at, "snapshot_at": snapshot_manifest["generated_at"],
                                 "game_version": None, "snapshot_id": snapshot_manifest["snapshot_id"]}
                    docs.append(doc)
                    canonical_docs[canonical_title] = doc
                    if len(docs) % 500 == 0:
                        print(f"Cleaned {len(docs)} Wiki articles", flush=True)
    if not all(any(doc["title"] == title for doc in docs) for title in ("Crops", "Fish", "Bundles", "Abigail")):
        raise ValueError("The snapshot does not cover all required core topics")
    for kind, topic in (("crops", "crops"), ("fish", "fishing"), ("bundles", "bundles"), ("villagers", "gifts")):
        for row in structured[kind]:
            identifier = hashlib.sha256((kind + ":" + str(row["id"]) + ":" + row["name"] + ":" + str(row.get("remixBundle", ""))).encode()).hexdigest()[:14]
            title = row["name"] + (" (remixed)" if row.get("remixBundle") else "")
            include = {"crops": ["description", "seasons", "growDays", "regrowDays", "seedName", "seedBuyPrices", "cropSellPrice", "harvestQuantity", "trellis", "giant"],
                       "fish": ["description", "seasons", "location", "weather", "time", "difficulty", "sellPrice", "usedIn"],
                       "bundles": ["room", "items", "itemsRequired", "reward", "remixBundle"],
                       "villagers": ["description", "birthday", "address", "marriageable", "loves", "likes", "neutrals", "dislikes", "hates"]}[kind]
            heading = f"{title}. {humanize(kind)} game data."
            if kind == "villagers":
                heading += " NPC gift preferences and friendship."
            text = heading + "\n" + "\n".join(f"{humanize(key)}: {field_text(row[key])}" for key in include if key in row)
            docs.append({"id": f"github-{identifier}", "title": title, "text": text, "source_url": f"{GITHUB_REPO}/blob/{GITHUB_COMMIT}/data/{kind}.json",
                         "source_type": "github", "categories": [topic], "license": "MIT (repository declaration)",
                         "revision_or_commit": GITHUB_COMMIT, "retrieved_at": source_retrieved_at, "game_version": None})
    for taste, items in structured["universal-gifts"].items():
        docs.append({"id": f"github-universal-{taste}", "title": f"Universal gifts: {taste}",
                     "text": f"Universal villager gift preferences: {taste}.\nItems: {field_text(items)}\nCheck individual villagers for exceptions.",
                     "source_url": f"{GITHUB_REPO}/blob/{GITHUB_COMMIT}/data/universal-gifts.json", "source_type": "github",
                     "categories": ["gifts"], "license": "MIT (repository declaration)", "revision_or_commit": GITHUB_COMMIT,
                     "retrieved_at": source_retrieved_at, "game_version": None})
    if len({d["id"] for d in docs}) != len(docs):
        raise ValueError("Duplicate document identities in source data")
    output = data_dir / "corpus.jsonl"
    temporary = data_dir / "corpus.preparing"
    with temporary.open("w", encoding="utf-8", newline="\n") as target:
        for doc in sorted(docs, key=lambda d: d["id"]):
            target.write(json.dumps(doc, ensure_ascii=False) + "\n")
    corpus_hash = digest(temporary)
    licenses = ROOT / "licenses"
    licenses.mkdir(parents=True, exist_ok=True)
    for url, filename in ((f"{GITHUB_RAW}/LICENSE", "structured-data-MIT.txt"),
                          (f"https://raw.githubusercontent.com/cristinakity/offline-stardew-valley-wiki/{SNAPSHOT_COMMIT}/CONTENT-LICENSE.md", "wiki-snapshot-content-license.txt")):
        with urllib.request.urlopen(url, timeout=60) as response:
            (licenses / filename).write_bytes(response.read())
    manifest = {"schema": 1, "created_at": source_retrieved_at, "corpus_sha256": corpus_hash,
                "document_count": len(docs), "language": "en", "preprocessing_version": "1.1.1",
                "deduplication": "Wiki redirects consolidated by canonical article heading, aliases retained; separate Wiki and GitHub provenance retained",
                "skipped": skipped, "snapshot_sha256": SHA256,
                "sources": [
                    {"name": "Stardew Valley Wiki · August 2026 snapshot", "source_type": "wiki", "url": "https://github.com/cristinakity/offline-stardew-valley-wiki/releases/tag/v2.0.0",
                     "download_url": URL, "license": WIKI_LICENSE, "revision_or_commit": SNAPSHOT_COMMIT, "snapshot_id": snapshot_manifest["snapshot_id"],
                     "snapshot_at": snapshot_manifest["generated_at"], "retrieved_at": source_retrieved_at, "status": "verified snapshot; live Wiki API returned HTTP 403 during setup",
                     "document_count": sum(d["source_type"] == "wiki" for d in docs)},
                    {"name": "Stardew Valley structured game data", "source_type": "github", "url": GITHUB_REPO,
                     "license": "MIT (repository declaration)", "revision_or_commit": GITHUB_COMMIT, "retrieved_at": source_retrieved_at,
                     "game_version": None, "document_count": sum(d["source_type"] == "github" for d in docs)}]}
    temporary.replace(output)
    write_json(data_dir / "corpus-manifest.json", manifest)
    print(json.dumps({"documents": len(docs), "wiki_documents": manifest["sources"][0]["document_count"], "github_documents": manifest["sources"][1]["document_count"], "sha256": corpus_hash}), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--data-dir", type=Path, default=ROOT / "data")
    parser.add_argument("--archive", type=Path, default=ROOT / "data" / "raw" / "wiki-content.tar.zst")
    parser.add_argument("--workers", type=int, choices=(1, 2, 4, 8), default=4)
    args = parser.parse_args()
    prepare(args.data_dir, args.archive, args.workers)
