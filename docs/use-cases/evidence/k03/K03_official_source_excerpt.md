# K03 Official Source Excerpt

## 1. GitHub REST API: Create an issue

- Docs: https://docs.github.com/en/rest/issues/issues#create-an-issue
- Endpoint: `POST /repos/{owner}/{repo}/issues`
- Page extract evidence: `K03_extract_request.json` / `K03_extract_response.txt` (request_id `d8394734afb84fb5bdd2d4e9bbd9fe64`; truncated at 50,000 characters, the Create an issue section is complete)
- API version: `X-GitHub-Api-Version: 2026-03-10` (noted in the official page header)

### Path parameters

| Parameter | Type | Required |
|---|---|---|
| `owner` | string | Yes |
| `repo` | string | Yes |

### Request body parameters

| Parameter | Type | Required | Notes |
|---|---|---|---|
| `title` | string / integer | Yes | Issue title |
| `body` | string | No | Issue body |
| `status` | string | No | Backlog / Todo / In progress / In review (public preview; ignored when not enabled) |
| `milestone` | null / string / integer | No | Milestone number |
| `labels` | array | No | Labels |
| `assignees` | array of strings | No | User logins to assign |
| `issue_field_values` | array of objects | No | Issue field values |
| `type` | string / null | No | Issue type |
| `parent_issue_id` | integer | No | Parent Issue ID |

### Official request example

```bash
# bash/zsh; write the JSON to a file first to avoid the apostrophe in I'm breaking the outer single quotes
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

Success: HTTP `201 Created`.

## 2. Octokit action.js README (pinned commit)

- Pinned commit: `90396cffcf11326f250f5c0ba35ca3df2898054c`
- URL: https://github.com/octokit/action.js/blob/90396cffcf11326f250f5c0ba35ca3df2898054c/README.md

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

> The above is an excerpt from the README source.
