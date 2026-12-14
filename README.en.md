# K-IC Benchmark

**Korean Interoperable Context Benchmark.** A dataset for testing whether a document or knowledge system, together with the model that uses it, handles context correctly: it holds 200 Korean business documents with their revision histories (400 versions in total), 500 questions with gold answers and evidence quotes, rule-based graders and a release validator. It needs only the Python standard library, no model calls and no network.

[한국어 README](README.md)

## What it measures

A fictional SaaS company, 다온플로우, has business (BIZ), engineering (DEV), customer (CUS) and policy (POL) documents that are written and then revised. A system receives the documents in five write waves and is then asked questions.

| Category | Questions | Tests |
|---|---:|---|
| R single-document reading | 115 | Find one fact in a long document |
| M multi-document synthesis | 70 | Combine or calculate across documents |
| K Korean surface variation | 54 | Colloquial phrasing, units, notation |
| N unanswerable | 37 | Say "not in the documents" instead of inventing a value |
| V versioning | 168 | Latest vs. past values, as-of reads, diffs, revision counts |
| A actions | 56 | Edit or create documents exactly, restore, refuse impossible edits |

Every gold answer is derived from a quoted passage of a specific revision, and the superseded value (`stale`) is a wrong answer. `python3 -m kicb` checks that answers are derivable, that questions do not contain their answers, and that the long document text added to every document does not disturb any gold answer.

## Dataset

| | |
|---|---|
| Documents | 200 (BIZ 53, DEV 58, CUS 47, POL 42), 43 document kinds |
| Revisions | 1–5 versions per document, 400 in total, written in 5 waves (200 / 148 / 45 / 6 / 1) |
| Questions | 500 (101 dev, 399 test; fixed by a hash of the question id) |
| Length | median about 4,760 characters per latest version (min 3,550, max 9,217) |
| Volume | about 0.58M tokens in the current versions, about 1.18M tokens across all 400 versions (`o200k_base`) |
| Language | Korean, synthetic |

Revisions are exact find-and-replace patches, so every system receives byte-identical bodies. As-of questions contain `{{wave:N}}` placeholders that you fill from the wall-clock end time of each write wave in your run.

## How a run works

1. The runner sends waves 1–5 (`release/waves.json`) to your agent, which stores the documents in the system; the end time of each wave is recorded.
2. Each question is asked in a fresh conversation with only the question text (`kicb.questions.render_question` fills the as-of placeholders).
3. Final answers are graded with `kicb.graders.grade_answer` (R, M, K, N, V), and document states read from the system before and after each task with `kicb.graders.grade_state` (A). Verdicts are `pass`, `fail` or `undetermined`.
4. `package` bundles scores per category, settings, cost, the wave ledger and the full conversation records into `submission.zip`. See [docs/RUN_PROTOCOL.md](docs/RUN_PROTOCOL.md).

The structure follows DolphinBench: the runner in `harness/` iterates the data, presents questions, grades and packages; you implement only the adapter methods that connect your agent and document system ([docs/DRIVER_CONTRACT.md](docs/DRIVER_CONTRACT.md)). `snapshot()` and `restore()` (read the system back, reset it between A tasks) are additions of this repository.

```bash
python3 -m harness.runner init                          # creates my_harness.py and run.json
# implement the TODO methods in my_harness.py
python3 -m harness.runner prepare
python3 -m harness.runner ingest --confirm-paid-calls   # 400 writes in 5 waves
python3 -m harness.runner evaluate --confirm-paid-calls # 444 questions and 56 A tasks
python3 -m harness.runner package                       # tmp/my-agent/submission.zip
```

`examples/offline_adapter.py` runs the whole pipeline with no model, which only shows that the pipeline works.

## Quick start

Python 3.11+ (checked on 3.11, 3.12 and 3.15). Nothing to install.

```bash
python3 -m kicb                                  # validate the dataset: 0 errors expected
python3 -m unittest discover -s tests -t .
python3 examples/grade_answers.py --oracle       # grader self-check: all 444 R/M/K/N/V questions pass with reference answers
python3 examples/grade_answers.py answers.jsonl --out verdicts.jsonl   # {"id": "Q-R-001", "answer": "..."} per line
```

Files for distribution are in `release/` (`corpus/<id>/r<k>.md`, `corpus.json`, `waves.json`, `questions.jsonl`, `manifest.json`). Record `dataset_sha256` from `manifest.json` with every result. Field reference: [docs/DATA_FORMAT.md](docs/DATA_FORMAT.md). How the dataset was built, what the validator does and does not guarantee, and how to extend it: [docs/CONSTRUCTION.md](docs/CONSTRUCTION.md).

Please tune on the dev split and report the test split. Gold answers for both are public, so do not train on this data or put answers in prompts.

## Limitations

- One fictional company; Korean only; documents and questions only, not agent actions on simulated apps.
- Document text was written with the help of LLMs (Claude Sonnet and Haiku) and filtered by the rule-based validator. It does not catch every semantic contradiction, and no human has reviewed every document. Please open an issue if you find an error.
- Questions are not yet certified by model runs with and without the documents, as DolphinBench certifies its tests.

## License

[Apache License 2.0](LICENSE). The evaluation design and reporting follow [DolphinBench](https://github.com/mem0ai/dolphinbench).
