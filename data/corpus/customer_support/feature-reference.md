---
doc_id: cs-feature-reference
title: Feature Reference
corpus: customer_support
category: product
version: "2.4"
effective_date: "2026-10-01"
---

# Feature Reference

## Projects and Workspaces

A **Workspace** is the top-level container for your organisation. Each Workspace has its own members, billing, and settings. Users can belong to multiple Workspaces with separate roles in each.

A **Project** lives inside a Workspace and contains tasks, files, and discussions. Projects support four view types: **Board** (Kanban columns), **List** (table view with sortable columns), **Timeline** (Gantt-style), and **Calendar**. All views show the same underlying tasks — switching views does not change or lose any data.

## Tasks

Tasks are the core unit of work. Each task can have:
- An **assignee** (one person) and **watchers** (any number of people who receive notifications)
- A **due date** and optional **start date**
- A **priority** (None, Low, Medium, High, Urgent)
- **Labels** (custom, per-workspace colour-coded tags)
- **Subtasks** (up to 5 levels deep)
- **Attachments** (files up to 250 MB each)
- **Time tracking** entries
- A **comments** thread with @mentions and emoji reactions

## Automations

Automations trigger actions when conditions are met. Example: "When a task moves to Done, assign it to QA and set priority to High." Automations are configured per-project under **Project Settings → Automations**. Each automation consists of a trigger, optional conditions, and one or more actions. Available on Professional and Enterprise plans only.

## Dashboards and Reporting

The **Workspace Dashboard** shows work across all projects. Widgets include: task count by status, overdue tasks, work by assignee, and burndown charts. Custom widgets can be pinned using the **+ Add Widget** button. Reports can be exported as CSV or PDF.

## Integrations

Built-in integrations are configured under **Settings → Integrations**. Each integration requires authorising Meridian to access the connected service. Removing an integration does not delete historical data synced from that service; it stops future sync only. See the **Integration List** document for the full list of available integrations.

## File Storage

Files attached to tasks are stored in Meridian's file system. Storage counts against your plan's limit. Files can be previewed inline (images, PDFs, office documents) or downloaded. Version history is available for uploaded files — click **Show Versions** on any file attachment.
