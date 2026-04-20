# AI Link Ingestor

Python project for importing links from `data/input/whatsapp_links.jsonl` into SQLite.

The current implementation initializes the database, imports normalized and deduplicated links, fetches generic web pages, uses a GitHub-specific extractor for GitHub repository pages, and uses a configurable X/Twitter fetcher for posts.

## Commands

```bash
uv sync
uv run ai-link-ingestor init-db
uv run ai-link-ingestor import-links
uv run ai-link-ingestor fetch --limit 5
uv run ai-link-ingestor fetch --platform github --limit 3
uv run ai-link-ingestor fetch --platform x --limit 3
uv run ai-link-ingestor inspect-fetches --limit 5
uv run ai-link-ingestor run-daily-update
uv run ai-link-ingestor run-daily-update --strict-new-only
uv run ai-link-ingestor run-full-rebuild
uv run ai-link-ingestor refresh-category memory_context
uv run ai-link-ingestor refresh-platform github
uv run ai-link-ingestor list-noisy-github
uv run ai-link-ingestor list-clean-github
uv run ai-link-ingestor github-quality-summary
uv run ai-link-ingestor summary
uv run ai-link-ingestor backfill-documents
uv run ai-link-ingestor semantic-summary
uv run ai-link-ingestor inspect-documents --limit 10
uv run ai-link-ingestor inspect-document-relations --limit 10
uv run ai-link-ingestor seed-categories
uv run ai-link-ingestor classify-documents
uv run ai-link-ingestor show-category-summary
uv run ai-link-ingestor seed-tags
uv run ai-link-ingestor tag-documents
uv run ai-link-ingestor show-tag-summary
uv run ai-link-ingestor inspect-tags --tag memory --exclude-weak --min-confidence 0.7 --limit 10
uv run ai-link-ingestor show-category-summary --primary-only --min-confidence 0.7
uv run ai-link-ingestor score-documents --primary-only --min-confidence 0.7
uv run ai-link-ingestor inspect-scores --limit 20
uv run ai-link-ingestor top-items --category memory_context --limit 3 --min-score 0.5
uv run ai-link-ingestor inspect-candidate-groups --category memory_context --limit 10
uv run ai-link-ingestor inspect-promotion-candidates --category memory_context --limit 10
uv run ai-link-ingestor promote-ranking-candidates --category memory_context --limit 20
uv run ai-link-ingestor inspect-unscored-candidates --category memory_context --limit 10
uv run ai-link-ingestor ranking-gaps
uv run ai-link-ingestor inspect-categories --category memory_context --limit 10
uv run ai-link-ingestor inspect-uncertain-categories --limit 10
uv run ai-link-ingestor inspect-document-quality --only-noisy --limit 10
uv run ai-link-ingestor mark-noisy-documents
uv run ai-link-ingestor inspect-duplicate-documents --limit 10
uv run ai-link-ingestor mark-duplicate-documents
uv run ai-link-ingestor export-jsonl
uv run ai-link-ingestor export-markdown
uv run ai-link-ingestor export-github
uv run ai-link-ingestor extract-workflows --limit 10
uv run ai-link-ingestor extract-top-workflows --category memory_context --limit 3 --min-score 0.6
uv run ai-link-ingestor inspect-workflows --limit 10
```

By default, the CLI reads `data/input/whatsapp_links.jsonl`, writes `data/links.sqlite3`, and saves raw fetched HTML under `data/cache`.

Use explicit paths when needed:

```bash
uv run ai-link-ingestor init-db --db-path data/links.sqlite3
uv run ai-link-ingestor import-links --input-path data/input/whatsapp_links.jsonl --db-path data/links.sqlite3
uv run ai-link-ingestor fetch --db-path data/links.sqlite3 --cache-dir data/cache --limit 5
uv run ai-link-ingestor fetch --db-path data/links.sqlite3 --cache-dir data/cache --platform github --limit 3
uv run ai-link-ingestor fetch --db-path data/links.sqlite3 --cache-dir data/cache --platform github --refresh
uv run ai-link-ingestor fetch --db-path data/links.sqlite3 --cache-dir data/cache --platform x --limit 3
uv run ai-link-ingestor inspect-fetches --db-path data/links.sqlite3 --limit 5
uv run ai-link-ingestor run-daily-update --db-path data/links.sqlite3 --input-dir data/input --cache-dir data/cache
uv run ai-link-ingestor run-daily-update --db-path data/links.sqlite3 --input-path data/input/whatsapp_links.jsonl --cache-dir data/cache --strict-new-only
uv run ai-link-ingestor run-full-rebuild --db-path data/links.sqlite3 --input-dir data/input --cache-dir data/cache
uv run ai-link-ingestor refresh-category memory_context --db-path data/links.sqlite3
uv run ai-link-ingestor refresh-platform github --db-path data/links.sqlite3 --cache-dir data/cache
uv run ai-link-ingestor list-noisy-github --db-path data/links.sqlite3 --limit 20
uv run ai-link-ingestor list-clean-github --db-path data/links.sqlite3 --limit 20
uv run ai-link-ingestor github-quality-summary --db-path data/links.sqlite3
uv run ai-link-ingestor summary --db-path data/links.sqlite3
uv run ai-link-ingestor backfill-documents --db-path data/links.sqlite3
uv run ai-link-ingestor semantic-summary --db-path data/links.sqlite3
uv run ai-link-ingestor inspect-documents --db-path data/links.sqlite3 --platform x --limit 10
uv run ai-link-ingestor inspect-document-relations --db-path data/links.sqlite3 --limit 10
uv run ai-link-ingestor seed-categories --db-path data/links.sqlite3
uv run ai-link-ingestor classify-documents --db-path data/links.sqlite3
uv run ai-link-ingestor show-category-summary --db-path data/links.sqlite3
uv run ai-link-ingestor seed-tags --db-path data/links.sqlite3
uv run ai-link-ingestor tag-documents --db-path data/links.sqlite3
uv run ai-link-ingestor show-tag-summary --db-path data/links.sqlite3
uv run ai-link-ingestor inspect-tags --db-path data/links.sqlite3 --tag memory --exclude-weak --min-confidence 0.7 --limit 10
uv run ai-link-ingestor show-category-summary --db-path data/links.sqlite3 --primary-only --min-confidence 0.7
uv run ai-link-ingestor score-documents --db-path data/links.sqlite3 --primary-only --min-confidence 0.7
uv run ai-link-ingestor inspect-scores --db-path data/links.sqlite3 --limit 20
uv run ai-link-ingestor top-items --db-path data/links.sqlite3 --category memory_context --limit 3 --min-score 0.5
uv run ai-link-ingestor inspect-candidate-groups --db-path data/links.sqlite3 --category memory_context --limit 10
uv run ai-link-ingestor inspect-promotion-candidates --db-path data/links.sqlite3 --category memory_context --limit 10
uv run ai-link-ingestor promote-ranking-candidates --db-path data/links.sqlite3 --category memory_context --limit 20
uv run ai-link-ingestor inspect-unscored-candidates --db-path data/links.sqlite3 --category memory_context --limit 10
uv run ai-link-ingestor ranking-gaps --db-path data/links.sqlite3
uv run ai-link-ingestor inspect-categories --db-path data/links.sqlite3 --category memory_context --limit 10
uv run ai-link-ingestor inspect-uncertain-categories --db-path data/links.sqlite3 --limit 10
uv run ai-link-ingestor inspect-document-quality --db-path data/links.sqlite3 --only-noisy --limit 10
uv run ai-link-ingestor mark-noisy-documents --db-path data/links.sqlite3
uv run ai-link-ingestor inspect-duplicate-documents --db-path data/links.sqlite3 --limit 10
uv run ai-link-ingestor mark-duplicate-documents --db-path data/links.sqlite3
uv run ai-link-ingestor export-jsonl --db-path data/links.sqlite3 --output-path data/exports/links.jsonl
uv run ai-link-ingestor export-markdown --db-path data/links.sqlite3 --output-path data/exports/links.md
uv run ai-link-ingestor export-github --db-path data/links.sqlite3 --output-path data/exports/github_repos.jsonl
uv run ai-link-ingestor extract-workflows --db-path data/links.sqlite3 --output-path data/exports/workflows.jsonl --limit 10
uv run ai-link-ingestor extract-top-workflows --db-path data/links.sqlite3 --category memory_context --limit 3 --min-score 0.6
uv run ai-link-ingestor inspect-workflows --db-path data/links.sqlite3 --limit 10
```

GitHub repository links are routed through the GitHub extractor first. It stores the repository owner, repository name, repository description, README or main repository content, final URL, and raw HTML path. If GitHub-specific extraction fails, the fetcher falls back to the generic web extractor for that link.

GitHub extraction stores meaningful repository content in `clean_main_text` and uses that as the primary GitHub text. Successful GitHub extraction is README-focused: repo description plus README content first, then a bounded repository file overview only if README content is unavailable. Raw HTML remains available through `raw_html_path` for debugging, but GitHub page chrome is not used as the downstream content source. Use these helpers to inspect extraction quality:

```bash
uv run ai-link-ingestor inspect-fetches --platform github --limit 5
uv run ai-link-ingestor list-noisy-github
uv run ai-link-ingestor list-clean-github
uv run ai-link-ingestor github-quality-summary
uv run ai-link-ingestor export-github
```

X/Twitter links are routed through the X fetcher. It extracts the post ID from `x.com` and `twitter.com` status URLs, stores post text, author, creation timestamp when available, media URLs, final URL, raw response path, and quoted tweet fields when available (`quoted_post_id`, `quoted_text`, `quoted_author`, `quoted_created_at`). It also stores `combined_text`, which joins the main tweet and quoted tweet into one downstream context field. Configuration is read from environment variables:

```bash
cp .env.example .env
```

The default method is `oembed`, which does not require credentials but returns less data. For API mode, set:

```bash
export X_FETCH_METHOD=api
export X_BEARER_TOKEN=...
```

Quoted tweet extraction is best-effort. API mode requests `referenced_tweets.id` expansions and stores the quoted tweet when the API includes it. oEmbed mode looks for nested tweet blockquotes in the embed HTML and stores quoted text when present.

For workflow extraction, `combined_text` is preferred over standalone tweet text so the model sees the relationship between the main tweet and quoted tweet.

Tweet link enrichment is one level deep. The X fetcher detects HTTP links in tweet text, expands redirects such as `t.co`, classifies the expanded URL, and fetches linked content with the existing platform fetchers. Results are stored in `extracted_links_json`, `linked_contents_json`, and `combined_context`. Failed linked pages are recorded with an error message but do not stop the tweet fetch.

Retry failed fetches:

```bash
uv run ai-link-ingestor fetch --retry-failed
```

Re-fetch already successful rows after extractor changes:

```bash
uv run ai-link-ingestor fetch --platform github --refresh
```

Exports are written to `data/exports/` by default:

```bash
uv run ai-link-ingestor export-jsonl
uv run ai-link-ingestor export-markdown
```

Use `summary` to inspect pipeline completion:

```bash
uv run ai-link-ingestor summary
```

## Pipeline Workflows

The project has a modular pipeline orchestrator in
`src/ai_link_ingestor/pipeline.py`. It composes the existing single-purpose
modules instead of replacing them:

- `importer.py`: import and deduplicate WhatsApp-exported links.
- `fetcher.py`, `x_fetcher.py`, `github_fetcher.py`: fetch and extract content.
- `semantic.py`, `semantic_enrichment.py`: backfill documents and relations.
- `document_quality.py`: mark noisy and duplicate documents.
- `categories.py`: classify documents.
- `tags.py`: tag documents.
- `scoring.py`: score documents.
- `workflows.py`: workflow extraction, still run explicitly when needed.

Each pipeline step logs start/end events and count summaries through Python
logging. Add `--verbose` to pipeline commands for debug-level logging.

### Daily Incremental Workflow

By default, `run-daily-update` is backlog-aware. It imports the latest JSONL file
from `data/input`, inserts only new links, fetches links without a successful
fetch, and scopes semantic, quality, classification, tagging, and scoring work
to new or changed rows where possible. It also closes older classification,
tagging, and scoring coverage gaps incrementally.

```bash
uv run ai-link-ingestor run-daily-update
```

Use an explicit export file when needed:

```bash
uv run ai-link-ingestor run-daily-update --input-path data/input/whatsapp_links.jsonl
```

Use strict new-only mode for daily WhatsApp exports when you want the run to
touch only links newly inserted from that import. This mode does not process
older pending fetch backlog, older unclassified documents, older untagged
documents, or older unscored documents. The pipeline output and logs include the
mode, newly inserted link count, and old backlog rows skipped.

```bash
uv run ai-link-ingestor run-daily-update --input-path data/input/whatsapp_links.jsonl --strict-new-only
```

For a bounded operational pass while checking setup, cap fetch work:

```bash
uv run ai-link-ingestor run-daily-update --limit 10 --verbose
uv run ai-link-ingestor run-daily-update --input-path data/input/whatsapp_links.jsonl --strict-new-only --limit 10 --verbose
```

### Full Rebuild Workflow

Use this only for major extractor, classification, tagging, or scoring changes.
It is the explicit full refresh path and may re-fetch existing links.

```bash
uv run ai-link-ingestor run-full-rebuild
```

Refresh only one platform during the full rebuild fetch phase:

```bash
uv run ai-link-ingestor run-full-rebuild --platform github
```

### Category Refresh Workflow

Use this when category review identifies stale downstream state for one category.
It reruns quality, classification, tagging, and scoring for documents currently
assigned to that category.

```bash
uv run ai-link-ingestor refresh-category memory_context
uv run ai-link-ingestor refresh-category agent_orchestration
uv run ai-link-ingestor refresh-category skills_extensions
```

### Platform Refresh Workflow

Use this when one platform extractor changes or needs a targeted refresh. It
re-fetches that platform and reruns downstream processing for the changed
documents.

```bash
uv run ai-link-ingestor refresh-platform github
uv run ai-link-ingestor refresh-platform x --limit 20
```

Workflow extraction is not part of the daily or rebuild pipeline commands. Run
`extract-workflows` or `extract-top-workflows` explicitly after ranking review
when procedure-level extraction is needed.

## Semantic Layer

The operational tables remain unchanged:

- `links`
- `link_fetches`

The semantic layer adds downstream-friendly tables:

- `documents`: one row per meaningful content object, such as a tweet, quoted tweet, GitHub README, linked article, web page, or paper.
- `document_relations`: relationships between documents, such as `quotes` and `links_to`.
- `document_metadata`: platform-specific JSON metadata for each document.
- `workflow_entries`: structured workflow records linked to semantic documents.

Backfill semantic documents from the current fetched rows:

```bash
uv run ai-link-ingestor backfill-documents
```

Inspect the semantic layer:

```bash
uv run ai-link-ingestor semantic-summary
uv run ai-link-ingestor inspect-documents --limit 10
uv run ai-link-ingestor inspect-documents --platform github --limit 10
uv run ai-link-ingestor inspect-document-relations --limit 10
```

Classify semantic documents into AI workflow categories:

```bash
uv run ai-link-ingestor seed-categories
uv run ai-link-ingestor classify-documents
uv run ai-link-ingestor show-category-summary
uv run ai-link-ingestor seed-tags
uv run ai-link-ingestor tag-documents
uv run ai-link-ingestor show-tag-summary
uv run ai-link-ingestor show-tag-summary --min-confidence 0.6
uv run ai-link-ingestor inspect-tags --tag memory --exclude-weak --min-confidence 0.7 --limit 10
uv run ai-link-ingestor show-category-summary --primary-only --min-confidence 0.7
uv run ai-link-ingestor score-documents --primary-only --min-confidence 0.7
uv run ai-link-ingestor inspect-scores --limit 20
uv run ai-link-ingestor top-items --category memory_context --limit 3 --min-score 0.5
uv run ai-link-ingestor inspect-candidate-groups --category memory_context --limit 10
uv run ai-link-ingestor inspect-promotion-candidates --category memory_context --limit 10
uv run ai-link-ingestor promote-ranking-candidates --category memory_context --limit 20
uv run ai-link-ingestor inspect-unscored-candidates --category memory_context --limit 10
uv run ai-link-ingestor ranking-gaps
uv run ai-link-ingestor inspect-categories --category memory_context --limit 10
uv run ai-link-ingestor inspect-categories --platform github --doc-type github_readme --limit 10
uv run ai-link-ingestor inspect-categories --category memory_context --clean-only --limit 10
uv run ai-link-ingestor inspect-categories --category memory_context --primary-only --min-confidence 0.7 --exclude-weak --limit 10
uv run ai-link-ingestor inspect-uncertain-categories --limit 10
```

Inspect and mark weak/noisy semantic documents before scoring:

```bash
uv run ai-link-ingestor inspect-document-quality --only-noisy --limit 10
uv run ai-link-ingestor mark-noisy-documents
uv run ai-link-ingestor inspect-categories --category memory_context --clean-only --limit 10
uv run ai-link-ingestor inspect-duplicate-documents --limit 10
uv run ai-link-ingestor mark-duplicate-documents
```

Score clean semantic documents for ranked category results:

```bash
uv run ai-link-ingestor score-documents --primary-only --min-confidence 0.7
uv run ai-link-ingestor inspect-scores --limit 20
uv run ai-link-ingestor top-items --category memory_context --limit 3 --min-score 0.5
uv run ai-link-ingestor inspect-candidate-groups --category memory_context --limit 10
uv run ai-link-ingestor inspect-promotion-candidates --category memory_context --limit 10
uv run ai-link-ingestor promote-ranking-candidates --category memory_context --limit 20
uv run ai-link-ingestor inspect-unscored-candidates --category memory_context --limit 10
uv run ai-link-ingestor ranking-gaps
```

Candidate grouping is a ranking-readiness inspection layer. It does not change
`top-items`. It groups related documents so a tweet plus its linked repository or
docs page, duplicate documents with the same canonical URL, and wrapper copies
around the same artifact can be reviewed as one candidate. The output includes
grouped document IDs, canonical URL, category, score coverage, unscored document
IDs, and duplicate/wrapper notes.

Promotion readiness is also review-focused. `inspect-promotion-candidates`
proposes durable secondary artifacts, such as linked GitHub READMEs or docs
pages, that may deserve ranking consideration when the current primary candidate
is a tweet or wrapper. `promote-ranking-candidates` is idempotent and does not
change category assignments; it only scores the proposed durable artifacts so
grouped ranking review has better score coverage. `inspect-unscored-candidates`
lists groups with partial or missing score coverage, including which unscored
documents are durable artifacts worth scoring first.

Use `ranking-gaps` before manual category review to find categories with low
average confidence, tweet-only dominated candidates, many unscored documents,
duplicate or wrapper artifacts, and strong secondary documents that may deserve
promotion:

```bash
uv run ai-link-ingestor inspect-candidate-groups --category agent_orchestration --limit 20
uv run ai-link-ingestor inspect-candidate-groups --category skills_extensions --limit 20
uv run ai-link-ingestor inspect-promotion-candidates --category agent_orchestration --limit 20
uv run ai-link-ingestor inspect-promotion-candidates --category skills_extensions --limit 20
uv run ai-link-ingestor inspect-unscored-candidates --category memory_context --limit 20
uv run ai-link-ingestor inspect-unscored-candidates --category agent_orchestration --limit 20
uv run ai-link-ingestor ranking-gaps
```

Workflow extraction reads fetched records from SQLite by default, or from an exported JSONL file with `--input-jsonl`. It uses a configurable LLM provider and writes structured workflow entries to `data/exports/workflows.jsonl`.

```bash
export WORKFLOW_LLM_PROVIDER=openai
export WORKFLOW_LLM_MODEL=gpt-5.4-mini
export OPENAI_API_KEY=...
uv run ai-link-ingestor extract-workflows --limit 10
uv run ai-link-ingestor extract-top-workflows --category memory_context --limit 3 --min-score 0.6
uv run ai-link-ingestor inspect-workflows --limit 10
```

Filter by platform:

```bash
uv run ai-link-ingestor extract-workflows --platform github --limit 10
```

Read from the exported dataset instead of SQLite:

```bash
uv run ai-link-ingestor extract-workflows --input-jsonl data/exports/links.jsonl --limit 10
```

## Development

```bash
uv run python -m unittest discover -s tests
```

# What i have done so far
- Created a Python project with uv
Built a CLI-based ingestion pipeline
Imported WhatsApp-exported links into SQLite
Normalized and deduplicated URLs
Detected platforms like X, GitHub, OpenAI, Anthropic, arXiv, YouTube, and web
Built non-X scraping with Scrapling
Added a GitHub-specific fetcher for cleaner repo extraction
Added an X/Twitter fetcher
Saved fetched content and raw cache fi PIPK scrappingles
Added inspection and export commands
Exported all records to JSONL and Markdown
Built workflow extraction logic that turns raw content into structured workflow entriesscreenshot
