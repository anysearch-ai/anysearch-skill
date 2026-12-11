# K04 Source Excerpt

- File: `apps/python-sdk/firecrawl/v2/utils/http_client.py`
- Repository: `firecrawl/firecrawl`
- Pinned commit: `7d8e92dc5d270b1247d60e809c3fd32f52e0e47b`
- URL: https://github.com/firecrawl/firecrawl/blob/7d8e92dc5d270b1247d60e809c3fd32f52e0e47b/apps/python-sdk/firecrawl/v2/utils/http_client.py

## 1. Constructor parameters (L21–L33)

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

## 2. POST retry (L65–L107)

```python
def post(
    self,
    endpoint: str,
    data: Dict[str, Any],
    headers: Optional[Dict[str, str]] = None,
    timeout: Optional[float] = None,
    retries: Optional[int] = None,
    backoff_factor: Optional[float] = None,
) -> requests.Response:
    """Make a POST request with retry logic."""
    ...
    last_exception = None
    num_attempts = max(1, retries)

    for attempt in range(num_attempts):
        try:
            response = requests.post(
                url,
                headers=headers,
                json=payload,
                timeout=timeout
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

> Line numbers: `last_exception` L84, `num_attempts` L85, `for` L87, sleep L98/L107; refer to the response in `K04_mcp_num_response.txt`.

## 3. Conclusion

- `max_retries=3`; when `retries` is not passed, `self.max_retries` is used;
- `num_attempts = max(1, retries)`: 3 attempts total (including the first), i.e., at most 2 retries;
- Base wait of 0.5 seconds (`backoff_factor=0.5`);
- After the `attempt`-th failure, wait `0.5 × 2^attempt` seconds, only when another attempt remains;
- Applies to HTTP `502` and `requests.RequestException`;
- Last attempt: a 502 response is returned directly; a `RequestException` is re-raised.

> The above is an excerpt from the source.
