---
doc_id: cs-api-reference
title: API Reference Summary
corpus: customer_support
category: developer
version: "2.0"
effective_date: "2026-10-01"
---

# API Reference Summary

## Authentication

The Meridian REST API uses Bearer token authentication. Generate a personal API token at **Profile → Developer → API Tokens**. Tokens are workspace-scoped — a token created in Workspace A cannot access Workspace B.

Include the token in every request:

```
Authorization: Bearer <your_token>
```

Tokens do not expire automatically. Revoke unused tokens from the same settings page. All API requests must use HTTPS. HTTP requests are rejected with a 301 redirect.

## Base URL and Versioning

```
https://api.meridianapp.com/v2/
```

The current stable version is `v2`. Version `v1` is deprecated as of 2026-07-01 and will be removed on 2027-01-01. Requests to `v1` endpoints return a `Deprecation` response header.

## Rate Limits

| Plan | Requests per minute | Requests per day |
|---|---|---|
| Free | 30 | 1,000 |
| Starter | 120 | 10,000 |
| Professional | 600 | 100,000 |
| Enterprise | Custom | Custom |

Rate limit status is returned in every response header: `X-RateLimit-Limit`, `X-RateLimit-Remaining`, `X-RateLimit-Reset`. When the limit is exceeded, the API returns `429 Too Many Requests`. Retry after the number of seconds specified in `Retry-After`.

## Key Endpoints

**Tasks**
- `GET /workspaces/{id}/tasks` — list tasks (filterable by project, status, assignee, due date)
- `POST /workspaces/{id}/tasks` — create a task
- `PATCH /tasks/{task_id}` — update a task
- `DELETE /tasks/{task_id}` — delete a task (moves to Trash)

**Projects**
- `GET /workspaces/{id}/projects` — list projects
- `POST /workspaces/{id}/projects` — create a project
- `GET /projects/{project_id}` — get project details

**Webhooks**
- `POST /workspaces/{id}/webhooks` — register a webhook URL
- Supported events: `task.created`, `task.updated`, `task.deleted`, `comment.created`
- Payloads are signed with HMAC-SHA256. Validate the `X-Meridian-Signature` header on receipt.

## Errors

The API returns standard HTTP status codes. Error bodies are JSON:

```json
{"error": "not_found", "message": "Task 12345 does not exist", "request_id": "req_abc123"}
```

Include the `request_id` when contacting support about an API error.
