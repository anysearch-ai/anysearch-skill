# K04 · Agent Finds a GitHub Implementation

- Task: C3 "Find open-source GitHub implementations by keyword or code snippet"
- Question: **Given only a repository and code features (no file name), find an implementation in a Python project that retries failed HTTP requests with increasing wait times, and give the code and source.**
- AnySearch entry: MCP `search` (`https://api.anysearch.com/mcp`, API key)
- Natural-language requirement ID: `7bf61ac17c284071bba370f19616c933` (repo only, no file name/path)
- Code symbol/parameter ID: `8fa8ecd091274717b0952e9222dc8c81` (repo only, no file name/path)
- File-name hint ID: `7df2f902d5ac4c899ca6250d4c4002f2` (repo only, no path)
- Confirmation ID: `5394879dac754a7e88b887c191c39d96` (repo + path)
- Attempt-count check ID: `913f0821815c42df9f48b10eab394104` (repo + path, query `num_attempts`)
- Raw records: `evidence/k04/K04_mcp_requirement_request.json`, `evidence/k04/K04_mcp_requirement_response.txt`, `evidence/k04/K04_mcp_symbol_request.json`, `evidence/k04/K04_mcp_symbol_response.txt`, `evidence/k04/K04_mcp_discovery3_request.json`, `evidence/k04/K04_mcp_discovery3_response.txt`, `evidence/k04/K04_mcp_request.json`, `evidence/k04/K04_mcp_response.txt`, `evidence/k04/K04_mcp_num_request.json`, `evidence/k04/K04_mcp_num_response.txt`

---

## 1. Question

To answer:

> Which Python project has a real implementation that retries failed HTTP requests with increasing wait times? Where is the code?

An answer like "library X supports retries" is not enough; you need to find the real file and real logic, then verify the source.

This document presents the existing calls as a reproducible flow. The code-feature query did not provide a file name or path, and the target file appeared in the response; the later queries show how to narrow down by file name and path. This document does not claim that this is the original trajectory of a single session executed from scratch.

---

## 2. AnySearch MCP Request and Response

Locating an implementation file takes four steps:

| Step | What the query provides | Result |
|---|---|---|
| 1 Natural-language requirement | repo only | Found only the old `firecrawl.backup.py`; did not hit the current SDK |
| 2 Code symbols/parameters | repo only, **no file name** | Result 1 is `v2/utils/http_client.py` |
| 3 File name | repo only | Narrowed using the file name produced in step 2 |
| 4 Path confirmation | `repo` + `path` | Locked onto and read the same file |

> The file name `http_client.py` comes from the step-2 response; step 3 only uses that already-returned file name to narrow down.

### 2.1 Step 1: Natural-language requirement (repo only)

```json
{
  "query": "Python HTTP request retry exponential backoff 502",
  "domain": "code",
  "sub_domain": "code.snippet",
  "sub_domain_params": {
    "repo": "firecrawl/firecrawl",
    "lang": "python"
  },
  "max_results": 5
}
```

Response (excerpt):

- Request ID: `7bf61ac17c284071bba370f19616c933`
- 1 result, 1152ms
- Returned `firecrawl.backup.py` (contains `requests` retry logic), **not** the current `v2/utils/http_client.py`.
- Conclusion: this natural-language query did not hit the chosen v2 file; a code-feature query did.

### 2.2 Step 2: Code symbols/parameters (repo only, no file name)

```json
{
  "query": "backoff_factor 502 max_retries",
  "domain": "code",
  "sub_domain": "code.snippet",
  "sub_domain_params": {
    "repo": "firecrawl/firecrawl",
    "lang": "python"
  },
  "max_results": 5
}
```

Response (excerpt):

- Request ID: `8fa8ecd091274717b0952e9222dc8c81`
- 3 results, 2756ms
- Result 1 is the target file:
  - `github.com/firecrawl/firecrawl / apps/python-sdk/firecrawl/v2/utils/http_client.py`
  - `https://github.com/firecrawl/firecrawl/blob/7d8e92dc5d270b1247d60e809c3fd32f52e0e47b/apps/python-sdk/firecrawl/v2/utils/http_client.py#L23-L299`
  - Pinned commit: `7d8e92dc5d270b1247d60e809c3fd32f52e0e47b`
  - **The file name `http_client.py` appears here for the first time**
- Result 2: `http_client_async.py` in the same directory (async version)
- Result 3: `__tests__/unit/v2/methods/test_tools.py`

Note: the query used only the three code features `max_retries`, `backoff_factor`, and `502`, with no file name or path. Raw records: `evidence/k04/K04_mcp_symbol_request.json`, `evidence/k04/K04_mcp_symbol_response.txt`.

### 2.3 Step 3: Narrow by file name (repo only, no path)

```json
{
  "query": "http_client.py max_retries backoff_factor requests.post 502",
  "domain": "code",
  "sub_domain": "code.snippet",
  "sub_domain_params": {
    "repo": "firecrawl/firecrawl",
    "lang": "python"
  },
  "max_results": 5
}
```

Response (excerpt):

- Request ID: `7df2f902d5ac4c899ca6250d4c4002f2`
- 2 results, 715ms
- Result 1 is the target file:
  - `github.com/firecrawl/firecrawl / apps/python-sdk/firecrawl/v2/utils/http_client.py`
  - `https://github.com/firecrawl/firecrawl/blob/7d8e92dc5d270b1247d60e809c3fd32f52e0e47b/apps/python-sdk/firecrawl/v2/utils/http_client.py#L23-L299`
  - Pinned commit: `7d8e92dc5d270b1247d60e809c3fd32f52e0e47b`
- Result 2 is `__tests__/unit/v2/methods/test_tools.py`, not the target implementation.

Note: this uses the file name `http_client.py` already returned in 2.2, not a query built from knowing the answer in advance; result 1 matches 2.2. Raw records: `evidence/k04/K04_mcp_discovery3_request.json`, `evidence/k04/K04_mcp_discovery3_response.txt`.

### 2.4 Step 4: Confirm/read with repo + path

```json
{
  "query": "Retry backoff_factor time.sleep exponential backoff",
  "domain": "code",
  "sub_domain": "code.snippet",
  "sub_domain_params": {
    "repo": "firecrawl/firecrawl",
    "path": "apps/python-sdk/firecrawl/v2/utils/http_client.py",
    "lang": "python"
  },
  "max_results": 3
}
```

Response (excerpt):

- Request ID: `5394879dac754a7e88b887c191c39d96`
- 1 result, 241ms
- Returned the same file:
  - `github.com/firecrawl/firecrawl / apps/python-sdk/firecrawl/v2/utils/http_client.py`
  - `https://github.com/firecrawl/firecrawl/blob/7d8e92dc5d270b1247d60e809c3fd32f52e0e47b/apps/python-sdk/firecrawl/v2/utils/http_client.py#L24-L299`

> The same file has different start lines in the 2.2 and 2.4 responses (`#L23` / `#L24`) because the matched lines differ between searches; the file and commit are the same. Cite the file path and commit.

---

## 3. Source verification

MCP re-run (recommended):

- Tool: `search`, `domain=code`, `sub_domain=code.snippet`;
- Step 2 (no file name): `sub_domain_params` is `{"repo":"firecrawl/firecrawl","lang":"python"}`, request ID `8fa8ecd091274717b0952e9222dc8c81`;
- Step 4 (repo + path): `sub_domain_params` is `{"repo":"firecrawl/firecrawl","path":"apps/python-sdk/firecrawl/v2/utils/http_client.py","lang":"python"}`, request ID `5394879dac754a7e88b887c191c39d96`;
- Attempt-count check: query `num_attempts`, request ID `913f0821815c42df9f48b10eab394104`, response `num_attempts = max(1, retries)` (L85);
- Returned pinned commit: `7d8e92dc5d270b1247d60e809c3fd32f52e0e47b`;
- Raw records: `evidence/k04/K04_mcp_symbol_request.json`, `evidence/k04/K04_mcp_symbol_response.txt`, `evidence/k04/K04_mcp_request.json`, `evidence/k04/K04_mcp_response.txt`, `evidence/k04/K04_mcp_num_request.json`, `evidence/k04/K04_mcp_num_response.txt`.

Pinned commit:

> `7d8e92dc5d270b1247d60e809c3fd32f52e0e47b`  
> https://github.com/firecrawl/firecrawl/blob/7d8e92dc5d270b1247d60e809c3fd32f52e0e47b/apps/python-sdk/firecrawl/v2/utils/http_client.py

Key code:

```python
def __init__(
    self,
    api_key: Optional[str],
    api_url: str,
    timeout: Optional[float] = None,
    max_retries: int = 3,
    backoff_factor: float = 0.5,
    origin: Optional[str] = None,
):
    self.api_key = api_key
    self.api_url = api_url
    self.timeout = timeout
    self.max_retries = max_retries
    self.backoff_factor = backoff_factor
```

```python
last_exception = None
num_attempts = max(1, retries)

for attempt in range(num_attempts):
    try:
        response = requests.post(
            url,
            headers=headers,
            json=payload,
            timeout=timeout,
        )

        if response.status_code == 502:
            if attempt < num_attempts - 1:
                time.sleep(backoff_factor * (2 ** attempt))
                continue

        return response

    except requests.RequestException as e:
        last_exception = e
        if attempt == num_attempts - 1:
            raise e
        time.sleep(backoff_factor * (2 ** attempt))
```

> Excerpted from L83–L107 of the pinned commit, with method-body indentation and some intermediate lines omitted; the definition of `num_attempts` is in `evidence/k04/K04_mcp_num_response.txt` (L85).

### What this code does

- `max_retries=3`: `retries` defaults to `self.max_retries` when not passed;
- `num_attempts = max(1, retries)`: with `retries=3` there are **3 attempts** total (including the first), i.e., at most 2 retries — not "3 retries + 1 initial attempt";
- `backoff_factor=0.5`: base wait of 0.5 seconds;
- After the `attempt`-th failure it waits `0.5 × 2^attempt` seconds, and only when there is another attempt:
  - 1st failure: wait 0.5 s;
  - 2nd failure: wait 1 s;
  - 3rd (last) attempt: no wait;
- Trigger conditions:
  - HTTP `502`: if not the last attempt → wait and retry; if the last attempt → return this 502 response directly without raising;
  - `requests.RequestException`: if not the last attempt → wait and retry; if the last attempt → re-raise the original exception.

### Official/repository source

- File: `apps/python-sdk/firecrawl/v2/utils/http_client.py`
- Repository: `firecrawl/firecrawl`
- Pinned commit: `7d8e92dc5d270b1247d60e809c3fd32f52e0e47b`
- The same directory also has `http_client_async.py` (async version, similar logic).

---

## 4. Conclusion

> Firecrawl's Python SDK implements HTTP retry + exponential backoff in `http_client.py`:  
> `max_retries=3`, `backoff_factor=0.5`, `num_attempts = max(1, retries)` means 3 attempts total, and after a failure it calls `sleep(0.5 * 2**attempt)`, effective for `502` and `requests.RequestException`.

> Locating path: the natural-language query only hit the old `firecrawl.backup.py`; switching to the code features `backoff_factor 502 max_retries` (no file name) put the target file in result 1.

This is a **real implementation file**, not an intro page saying "some library supports retries".

---

## 5. Reproduction steps

1. Send `evidence/k04/K04_mcp_requirement_request.json` (repo only, no file name/path);
2. Open `evidence/k04/K04_mcp_requirement_response.txt` and confirm it returns `firecrawl.backup.py`, not the target file;
3. Send `evidence/k04/K04_mcp_symbol_request.json` (repo only, query uses only `backoff_factor 502 max_retries`);
4. Open `evidence/k04/K04_mcp_symbol_response.txt` and confirm result 1 is `v2/utils/http_client.py`, and note where the file name first appears;
5. Send `evidence/k04/K04_mcp_discovery3_request.json` (narrow with the file name returned by the symbol query, still without a path) and confirm it still returns the same file;
6. Send `evidence/k04/K04_mcp_request.json` (repo + path) and confirm it still returns the same file;
7. Send `evidence/k04/K04_mcp_num_request.json`, open the response, and verify `num_attempts = max(1, retries)`;
8. Open the pinned commit of `http_client.py` and verify `max_retries=3`, `backoff_factor=0.5`, and `time.sleep(backoff_factor * (2 ** attempt))`;
9. Compare with the "Trigger conditions" and "wait time" notes in this case;
10. To actually trigger a retry, create a separate test environment and record the result.
