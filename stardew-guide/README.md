# Stardew Guide

Stardew Guide searches the Stardew Valley Wiki and structured game data. Ask in English about crops, fishing, Community Center bundles, or villager gifts. Open a result to read the indexed text and check its source. The app also lets you compare a BM25 baseline with BM25 plus game-specific query expansion.

## Run on Windows

Install 64-bit Python 3.12 and JDK 21. Use the complete project folder, including the bundled corpus and built frontend. Open PowerShell in that folder and run the launch command.

```powershell
python start.py
```

Open [localhost:8000](http://localhost:8000). The first launch downloads the Python packages into `.venv` and builds the Lucene index from the included data. Later launches reuse both. If the launcher cannot find Java 21, set `JAVA_HOME` to the JDK 21 installation folder. Press Ctrl+C in PowerShell to stop the app.

## Search and compare

Choose a topic to narrow the results or leave **All topics** selected. Enter a question and select **Search**. Click a result title to preview the indexed text. **Source & version** contains the original link, revision or commit, retrieval date, and license.

| Topic | Try this query |
| --- | --- |
| Crops | `How do I grow and fertilize crops in the spring?` |
| Fishing | `catfish spring` |
| Bundles | `spring crops bundle parsnip potato green bean cauliflower` |
| Gifts | `What presents does Abigail love?` |

With the Abigail query entered, select **Compare methods**. The two columns show the top 10 for the same question and topic. The expanded query adds `gift` and `friendship`. In the Gifts comparison, Abigail's Wiki article moves from third to second. Open **Inspect executed query** to see which terms went to Lucene.

## Data sources

MediaWiki is the software behind the Stardew Valley Wiki. Its Action API returns article HTML, categories, and revision IDs as JSON. The automated collector received a Cloudflare HTTP 403, so we saved four responses from the official API in a browser on November 18, 2026. The importer uses those responses to update Crops, Catfish, Bundles, and Abigail by page ID. In the app, **Source & version** links to each exact revision. [Saved responses](data/mediawiki-browser-sample.json) · [MediaWiki API documentation](https://www.mediawiki.org/wiki/API:Action_API)

The search index contains **2,235 records**. Four Wiki articles come from the saved API responses, 2,007 from the August 11, 2026 Wiki snapshot, and 224 from pinned GitHub game data. The importer removes navigation, retains table content, and indexes alternate names under their canonical article. The manifest records the sources, page revisions, and checksums. [Corpus manifest](data/corpus-manifest.json) · [Sources and licenses](data/LICENSE.txt)

## How it works

1. The index builder sends each record's title, aliases, and body to Anserini. It builds a Lucene index with the English analyzer. The corpus checksum identifies the input used for each index.
2. Both search methods remove common question words and use the same analyzer, index, and BM25 settings (`k1 = 0.9`, `b = 0.4`). The expanded method looks up game terms and adds new analyzed terms with weight `0.35` alongside the original terms at weight `1.0`. [Expansion dictionary](data/expansions.json)
3. FastAPI runs retrieval through Pyserini and returns document scores, snippets, and source metadata. The React interface displays the rankings and explains which terms each method used. Topic filters apply to the same retrieved corpus.

| Where to look | What it does |
| --- | --- |
| [pipeline/](pipeline/) | Import the corpus, collect from the Wiki API, and build the index |
| [backend/app/search.py](backend/app/search.py) | Analyze query terms, score documents, and apply topic filters |
| [frontend/src/](frontend/src/) | Search, source previews, side-by-side rankings, and evaluation pages |
| [evaluation/](evaluation/) | Question set, metric calculations, and reproduction from exported runs |

## Evaluation

The dataset contains 24 questions adapted from player discussions. Eight are in the development split and 16 are in the test split. For each question, the review screen pools both methods' top 10, removes duplicates, and hides the rankings. Reviewers score each document as 0 for unrelated, 1 for partly useful, or 2 for directly relevant.

A fresh install opens a draft dataset. To run a new evaluation, open **Evaluation**, review all questions, and select **Freeze reviewed dataset**. Choose **Test**, set the cutoff to **Top 10**, and select **Run evaluation**. Open **Question-level results** to see each ranking, or use **Export results** to save the report, questions, judgments, and ranked runs.

The v4 evaluation uses the refreshed index described above. The frozen dataset contains 254 confirmed relevance judgments, with 171 from the 16 test questions. The report records the corpus checksum and the frozen dataset checksum.

MRR@10 averages the reciprocal rank of the first result graded 1 or 2. nDCG@10 gives more credit to highly relevant results near the top and measures the score against the ideal ordering of the judged documents. Unjudged results count as 0. The two questions with no positive result in either top 10 remain in the average.

| Method | MRR@10 | nDCG@10 |
| --- | ---: | ---: |
| BM25 | 0.8438 | 0.7155 |
| BM25 + expansion | 0.8438 | 0.7199 |

Expansion raised nDCG on four test questions, lowered it on two, and tied on ten.

The [included results](results/test-v4/) contain the confirmed CSV, frozen dataset, qrels, both ranked runs, and the per-question report. To recalculate the scores from those files, run `python -m evaluation.reproduce results/test-v4` from the project folder.
