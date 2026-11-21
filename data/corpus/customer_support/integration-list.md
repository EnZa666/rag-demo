---
doc_id: cs-integration-list
title: Integration List
corpus: customer_support
category: integrations
version: "2.4"
effective_date: "2026-10-01"
---

# Integration List

## Communication

| Integration | Plans | What it does |
|---|---|---|
| **Slack** | Starter, Pro, Enterprise | Posts task notifications to channels; create tasks from Slack messages using `/meridian` command |
| **Microsoft Teams** | Pro, Enterprise | Posts notifications to Teams channels; supports adaptive card formatting |
| **Email (send-only)** | All plans | Sends task and comment notifications from no-reply@meridianapp.com |

## Code and Development

| Integration | Plans | What it does |
|---|---|---|
| **GitHub** | All plans | Links pull requests and commits to tasks; auto-closes tasks when a linked PR merges |
| **GitLab** | All plans | Same as GitHub; supports both cloud and self-hosted GitLab instances |
| **Bitbucket** | Pro, Enterprise | Links commits and pull requests |
| **Jira** | Pro, Enterprise | Two-way sync of issues and tasks; maps Jira issue types to Meridian task types |

## File Storage

| Integration | Plans | What it does |
|---|---|---|
| **Google Drive** | All plans | Attach Drive files to tasks without uploading; previews inline |
| **Dropbox** | All plans | Attach Dropbox files to tasks |
| **OneDrive** | Starter, Pro, Enterprise | Attach OneDrive and SharePoint files |
| **Box** | Pro, Enterprise | Attach and preview Box files |

## CRM and Sales

| Integration | Plans | What it does |
|---|---|---|
| **Salesforce** | Pro, Enterprise | Sync opportunities and accounts; create tasks from Salesforce records |
| **HubSpot** | Pro, Enterprise | Sync deals and contacts; link Meridian projects to HubSpot pipelines |

## Automation Platforms

| Integration | Plans | What it does |
|---|---|---|
| **Zapier** | Starter, Pro, Enterprise | 500+ trigger/action combinations with other apps |
| **Make (Integromat)** | Pro, Enterprise | Visual workflow automation; supports complex multi-step scenarios |
| **n8n** | Pro, Enterprise | Self-hosted automation; uses Meridian webhooks as triggers |

## Calendar and Time

| Integration | Plans | What it does |
|---|---|---|
| **Google Calendar** | All plans | Sync task due dates to Google Calendar (one-way) |
| **Outlook Calendar** | Starter, Pro, Enterprise | Sync task due dates to Outlook Calendar (one-way) |
| **Harvest** | Pro, Enterprise | Log time entries against tasks directly from Harvest |
| **Toggl** | All plans | Start Toggl timers from Meridian tasks; sync tracked time back |

## Webhooks (Custom)

Professional and Enterprise customers can register custom webhook URLs to receive real-time event payloads for any event type. See the **API Reference Summary** for the webhook payload format and event list.
