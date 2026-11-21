---
doc_id: cs-release-notes-v2
title: "Release Notes — v2.x (Current)"
corpus: customer_support
category: releases
version: "2.4"
effective_date: "2026-10-01"
---

# Release Notes — v2.x (Current)

## v2.4 — October 2026

**New features**

- **AI task summaries**: Ask Meridian AI to summarise a task thread or generate a status update. Available on Professional and Enterprise plans. Uses your existing LLM provider configuration or Meridian's shared model.
- **Custom webhooks per project**: Webhooks can now be scoped to a single project rather than the entire workspace.
- **Bulk task reassignment**: Select multiple tasks in List view and reassign them all at once using the bulk actions toolbar.

**Improvements**

- Timeline view now supports drag-to-resize task bars for quick duration changes.
- File previews load 40% faster for files under 10 MB.
- API rate limit headers are now included on all responses, including errors.

**Fixes**

- Fixed: notifications were not sent when a task was reassigned via the API.
- Fixed: CSV export included deleted subtasks.
- Fixed: SSO session was invalidated after exactly 24 hours regardless of session timeout setting.

## v2.3 — August 2026

**New features**

- **Recurring tasks**: Set any task to repeat daily, weekly, monthly, or on a custom schedule. When a recurring task is marked done, the next occurrence is created automatically.
- **Zapier native integration**: New actions and triggers available in the Meridian Zapier app; replaces the previous webhook-based Zapier setup.
- **Guest seats at no charge**: External collaborators can now be invited as Guests (view and comment only) without consuming a paid seat.

**Improvements**

- Dashboard widget loading time reduced by 60%.
- Global search now indexes task comments.

## v2.2 — June 2026

**New features**

- **Microsoft Teams integration**: Task notifications and `/meridian` slash command available in Teams channels.
- **FIDO2 / WebAuthn support**: Hardware security keys (YubiKey, Apple Touch ID, Windows Hello) can now be used for two-factor authentication.
- **Data residency for EU**: Enterprise customers can now select EU (eu-west-1) as their data region at workspace creation time.

## v2.1 — April 2026

**New features**

- **Bring Your Own Key (BYOK)**: Enterprise customers can provide their own AWS KMS key for data-at-rest encryption.
- **Audit log export**: Workspace audit log can now be exported as CSV from Settings → Audit Log.
- **Calendar view**: New project view type alongside Board, List, and Timeline.

## v2.0 — January 2026

v2.0 introduced the current API version (`/v2/`), the new dashboard engine, automations, and SSO. See the full v2.0 migration guide at help.meridianapp.com/v2-migration.
