---
doc_id: cs-release-notes-v1
title: "Release Notes — v1.x (Legacy)"
corpus: customer_support
category: releases
version: "1.9"
effective_date: "2026-01-01"
---

# Release Notes — v1.x (Legacy)

> **Important**: Meridian v1.x reached end-of-life on 2026-01-01. The v1 API was deprecated on 2026-07-01 and will be removed on 2027-01-01. All customers should migrate to v2.x. See the v2 migration guide at help.meridianapp.com/v2-migration.

## v1.9 — November 2025

**New features**

- **Task dependencies**: Mark a task as blocked by another task. The blocked task is visually flagged until the blocking task is marked done.
- **CSV export**: Export task lists to CSV from any project view.
- **Email notifications for mentions**: @mentions in task comments now trigger email notifications.

**Fixes**

- Fixed: board view columns occasionally reordered on page reload.
- Fixed: file upload failed silently for files with Unicode characters in the filename.

## v1.8 — September 2025

**New features**

- **Subtasks**: Tasks can now have up to 3 levels of subtasks (v2 expanded this to 5 levels).
- **GitHub integration (beta)**: Link pull requests to tasks. The integration was redesigned in v2.0.
- **Time tracking**: Log time against tasks from the task detail panel.

## v1.7 — July 2025

**New features**

- **Timeline view (beta)**: Gantt-style project view. The beta version did not support drag-to-resize; this was added in v2.4.
- **Google Drive integration**: Attach Drive files to tasks.

**Deprecation notice**

- The `/v1/workspaces/{id}/tasks/bulk` endpoint was deprecated in v1.7. Use the standard task update endpoint with multiple requests instead. This endpoint was removed in v2.0.

## v1.6 — May 2025

**New features**

- **Slack integration**: Task notifications in Slack channels. The `/meridian` Slack command was added in v2.3; v1.x only supported notifications, not commands.
- **Role-based access control**: Owner, Admin, Member roles introduced. Guest role was added in v2.3.

## v1.0 — January 2025

Initial public release. Core features: projects, tasks, Board view, List view, file attachments, and email support.

**Key differences from v2.x**

- No automations (added in v2.0)
- No SSO (added in v2.0)
- No dashboard/reporting engine (added in v2.0)
- API rate limits were 10× lower than v2.x limits
- Maximum file size was 50 MB (v2.x raised this to 250 MB)
- 2FA was TOTP-only (WebAuthn added in v2.2)
