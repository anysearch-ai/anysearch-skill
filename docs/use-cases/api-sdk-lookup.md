# K03 · API Parameters and SDK Usage

- Task: B5 "Look up the parameters of an API and SDK call examples"
- Question: **Which parameters are needed to create an Issue with the GitHub API, and how do you call it with Octokit?**
- AnySearch entry: MCP `search` (`https://api.anysearch.com/mcp`, API key)
- Primary request ID: `cb0148ad8a9342719f70fe81d49be7b6`
- Supplementary request ID: `0cd39dc2ce584836be6e9d1e526fba5f`
- Official page extract ID: `d8394734afb84fb5bdd2d4e9bbd9fe64`
- Raw records: `evidence/k03/K03_mcp_request.json`, `evidence/k03/K03_mcp_response.txt`, `evidence/k03/K03_mcp2_request.json`, `evidence/k03/K03_mcp2_response.txt`, `evidence/k03/K03_extract_request.json`, `evidence/k03/K03_extract_response.txt`

---

## 0. Environment and Versions

- Client: AnySearch MCP Streamable HTTP
- Server: `anysearch-mcp-server` 1.0.0, protocol `2025-03-26`
- Auth: API key
- Query: `domain=code`, `sub_domain=code.doc`
- Official cross-check: GitHub REST API docs (`X-GitHub-Api-Version: 2026-03-10`)
- Octokit source: `octokit/action.js` README, pinned commit `90396cffcf11326f250f5c0ba35ca3df2898054c`
- Not executed: SDK call; Octokit was not installed or initialized (local Node v24.14.0); source review only

---

## 1. Question

To create a GitHub Issue, you need to know:

1. Which REST endpoint to call;
2. What the path parameters are;
3. Which request-body fields are required and which are optional;
4. How to write it with the Octokit JS SDK.

---

## 2. AnySearch MCP Request and Response

### Primary request

```json
{
  "query": "GitHub REST API create an issue parameters Octokit",
  "domain": "code",
  "sub_domain": "code.doc",
  "max_results": 5
}
```

### Response (excerpt)

- Request ID: `cb0148ad8a9342719f70fe81d49be7b6`
- 5 results, 510ms

| # | Title | URL | Notes |
|---|---|---|---|
| 1 | Getting started with the REST API | https://github.com/github/docs/blob/8cd1075179df75319912891d6620c9cb78eefb4d/content/rest/using-the-rest-api/getting-started-with-the-rest-api.md | GitHub docs source file with a Create an issue example |
| 2 | github.com/octokit/action.js — README.md | https://github.com/octokit/action.js/blob/90396cffcf11326f250f5c0ba35ca3df2898054c/README.md | Contains the “Create an issue using REST API” code |
| 3 | github.com/octokit/octokit.js — README.md | https://github.com/octokit/octokit.js/blob/bc34deaf357486594c41f167c05921d16e6aabe9/README.md | Explains that `octokit.rest` endpoint methods are generated from the GitHub OpenAPI |
| 4 | Create an issue (third-party Action) | https://github.com/maxkomarychev/oction-create-issue/blob/a5b6162a3aa4c1b429c87423d008d30a3c7a8a17/README.md | Third-party GitHub Action that wraps `POST /repos/{owner}/{repo}/issues`; its parameter table cites an older API doc |
| 5 | Custom Safe Outputs | https://github.com/github/gh-aw/blob/3decf5979cd1661c7cbd71b6701ef7c150ec6e9c/docs/src/content/docs/reference/custom-safe-outputs.md | GitHub-internal `gh-aw` docs; mentions that `createIssue` accepts Octokit parameters; not an official API reference |

### Supplementary request

```json
{
  "query": "Create an issue POST /repos/{owner}/{repo}/issues title body labels assignees",
  "domain": "code",
  "sub_domain": "code.doc",
  "max_results": 5
}
```

- Request ID: `0cd39dc2ce584836be6e9d1e526fba5f`
- The response contains a third-party "Create Issue with GitHub" parameter table plus official doc links; the official parameter table in §3 (official cross-check) still takes precedence.
- Raw records: `evidence/k03/K03_mcp2_request.json`, `evidence/k03/K03_mcp2_response.txt`

**Note:** The MCP top 5 did not place the official GitHub "Create an issue" page first; the official page was extracted separately with MCP `extract` in §3.

---

## 3. Official Cross-Check: GitHub REST API

Official docs:

> https://docs.github.com/en/rest/issues/issues#create-an-issue

MCP page extract (used to verify the parameters, example, and 201 below):

- Request: `evidence/k03/K03_extract_request.json` (`extract`, `url=https://docs.github.com/en/rest/issues/issues#create-an-issue`)
- Response: `evidence/k03/K03_extract_response.txt`, request_id `d8394734afb84fb5bdd2d4e9bbd9fe64`
- Note: the response is truncated at 50,000 characters; the `Create an issue` section is fully preserved

Endpoint:

```text
POST /repos/{owner}/{repo}/issues
```

### Path parameters

| Parameter | Type | Required | Notes |
|---|---|---|---|
| `owner` | string | Yes | Repository owner |
| `repo` | string | Yes | Repository name (without `.git`) |

### Request body parameters

| Parameter | Type | Required | Notes |
|---|---|---|---|
| `title` | string / integer | **Yes** | Issue title |
| `body` | string | No | Issue body |
| `status` | string | No | `Backlog` / `Todo` / `In progress` / `In review`; public preview, ignored when the repository has not enabled issue statuses |
| `milestone` | null / string / integer | No | Milestone number to associate |
| `labels` | array | No | Labels |
| `assignees` | array of strings | No | User logins to assign |
| `issue_field_values` | array of objects | No | Issue field values (requires Issue fields enabled on the repository) |
| `type` | string / null | No | Issue type (requires push permission) |
| `parent_issue_id` | integer | No | Parent Issue ID (to create as a sub-issue) |

### Official request example

```bash
# Example is for bash/zsh. Write the JSON to a file first so the apostrophe in the body (I'm) does not break the outer single quotes
cat > issue.json <<'JSON'
{"title":"Found a bug","body":"I'm having a problem with this.","assignees":["octocat"],"milestone":1,"labels":["bug"]}
JSON

curl -L \
  -X POST \
  -H "Accept: application/vnd.github+json" \
  -H "Authorization: Bearer <YOUR-TOKEN>" \
  -H "X-GitHub-Api-Version: 2026-03-10" \
  https://api.github.com/repos/OWNER/REPO/issues \
  --data @issue.json
```

> In PowerShell, `curl` is an alias for `Invoke-WebRequest`: use `curl.exe --data "@issue.json"`, or `Invoke-RestMethod -Body (Get-Content issue.json -Raw)`.

On success: HTTP `201 Created`.

---

## 4. Official Cross-Check: Octokit (JS)

Pinned commit:

> https://github.com/octokit/action.js/blob/90396cffcf11326f250f5c0ba35ca3df2898054c/README.md

Two ways shown in the README:

```js
import { Octokit } from "@octokit/action";

const octokit = new Octokit();
const [owner, repo] = process.env.GITHUB_REPOSITORY.split("/");

const { data } = await octokit.request("POST /repos/{owner}/{repo}/issues", {
  owner,
  repo,
  title: "My test issue",
});
console.log("Issue created: %s", data.html_url);
```

Or:

```js
await octokit.issues.create({ owner, repo, title: "My test issue" });
```

---

## 5. Conclusion

- The endpoint for creating an Issue is `POST /repos/{owner}/{repo}/issues`;
- Required: `owner` and `repo` (path parameters) plus `title` (request body);
- Optional: `body`, `status`, `milestone`, `labels`, `assignees`, `issue_field_values`, `type`, `parent_issue_id`, and others;
- With the Octokit JS SDK you can use `octokit.request(...)` or `octokit.issues.create(...)`;
- The official success status is `201 Created`.

### Scope and boundaries

- **Applies to**: looking up REST endpoints, required/optional parameters, and SDK method names and call shapes, with official sources and a pinned commit;
- **Applies only to**: the JavaScript Octokit SDK (the `@octokit/action` README style); Python, Ruby, and other SDKs are not covered;

### How AnySearch performed

- **Found** runnable Octokit code (results 2 and 3: `action.js` / `octokit.js`);
- **Did not directly return** the official GitHub "Create an issue" parameter page (it was not in the top 5); the official page was extracted separately with MCP `extract`;
- Result 1 is GitHub docs' `Getting started with the REST API` (which includes a Create an issue example); result 4 is the third-party Action `oction-create-issue`, and result 5 is GitHub-internal `gh-aw` docs. The last two mention creating an Issue but are neither the official parameter page nor Octokit official library docs.

---

## 6. Reproduction steps

1. Send the request in `evidence/k03/K03_mcp_request.json`;
2. Open `evidence/k03/K03_mcp_response.txt` and verify the `request_id` and the titles and URLs of the 5 results;
3. Send `evidence/k03/K03_extract_request.json` (`extract`), open `evidence/k03/K03_extract_response.txt`, and verify the request_id and the `Create an issue` section;
4. Open the official docs `https://docs.github.com/en/rest/issues/issues#create-an-issue` and compare the "Path parameters + Request body parameters" tables;
5. Open the pinned Octokit README commit and verify the code;
6. Use "Scope and boundaries" to confirm which conclusions have evidence and which do not;
7. If you want to execute the SDK, create a separate test repository and record the actual call result.
