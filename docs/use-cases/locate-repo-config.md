# Locate Repo Config Loading (Closed-Book)

- **Task**: Locate where `encode/uvicorn` loads `.env` files, environment variables, and logging config — without cloning the repo or passing any file path or function name.
- **Route**: `code.snippet` (`https://api.anysearch.com/mcp`)
- **Pinned commit**: [`kludex/uvicorn@a99c1b76`](https://github.com/kludex/uvicorn/blob/a99c1b76ee9caea67ff98e2ccc457bd372db193f/uvicorn/config.py)
- **Raw logs**: [`evidence/k06/`](./evidence/k06/) (`1b31d804...`, `42259a57...`)

## 1. Closed-Book Discovery (`repo` + generic tokens only)

```json
{
  "query": "env_file load config",
  "domain": "code",
  "sub_domain": "code.snippet",
  "sub_domain_params": { "repo": "encode/uvicorn", "lang": "Python" },
  "max_results": 5
}
```

**Result** (`request_id: 1b31d80423c44acf9d2b14c08de892b4`, `473ms`, auto-resolved `encode/uvicorn` → `kludex/uvicorn`):

| # | File | Role |
|---|---|---|
| 1 | `uvicorn/config.py` | **Target** — `class Config`, `env_file`, `log_config` |
| 2 | `uvicorn/main.py` | CLI flags (`--workers` / `$WEB_CONCURRENCY`) constructing `Config` |
| 3 | `tests/test_config.py` | Excluded (unit tests) |

## 2. Two-Step Full Read (`read_id` + `query="continue"`)

Fetch `read_id` with `precision: "true"`, then read all 617 lines (`request_id: 42259a57c75b437da210d8dce6d78c14`, `333ms`):

```json
{
  "query": "continue",
  "domain": "code",
  "sub_domain": "code.snippet",
  "sub_domain_params": {
    "read_id": "github.com/kludex/uvicorn@a99c1b76ee9caea67ff98e2ccc457bd372db193f:uvicorn/config.py"
  },
  "max_results": 1
}
```

## 3. Verified Implementation (`uvicorn/config.py`)

```python
if env_file is not None:
    from dotenv import load_dotenv
    load_dotenv(dotenv_path=env_file)

if workers is None and "WEB_CONCURRENCY" in os.environ:
    self.workers = int(os.environ["WEB_CONCURRENCY"])

self.configure_logging()
```

- `.env` loading: `load_dotenv(dotenv_path=env_file)` inside `Config.__init__`.
- Env fallback: `os.environ["WEB_CONCURRENCY"]` sets `self.workers` when `workers is None`.
- Logging & runtime init: `self.configure_logging()` and `Config.load()`.

## Scope & Reproduction

- **Use when**: Inspecting config or entry-point logic in an **uncloned** public GitHub repo.
- **Skip when**: Repo is already cloned locally (use `ripgrep` instead).
- **Reproduce**: Re-run `evidence/k06/K06_discovery_request.json` → `K06_precision_request.json` → `K06_read_request.json`.
