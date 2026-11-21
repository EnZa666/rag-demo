---
doc_id: it-helpdesk-sla
title: Help Desk SLA
corpus: internal_it
category: operations
version: "2.3"
effective_date: "2026-01-01"
---

# Help Desk SLA

## How to Contact IT

| Channel | Use For | Hours |
|---|---|---|
| **Jira Service Management** (IT portal) | All non-urgent requests | 24/7 (responses during business hours) |
| **Slack #it-help** | Quick questions, urgent issues | Business hours; urgent out-of-hours via @it-oncall |
| **Email**: it@meridianapp.com | Formal requests, vendor communication | Business hours |

For security incidents, contact security@meridianapp.com and @security-team in Slack at any hour.

Business hours are **09:00–18:00 Monday–Friday** in both San Francisco (PT) and London (GMT/BST). IT covers both time zones; the team is globally distributed.

## Response SLAs

| Priority | Definition | First Response | Resolution Target |
|---|---|---|---|
| **P1 — Critical** | Blocking work for 5+ employees or a security incident | 15 minutes | 2 hours |
| **P2 — High** | Individual fully blocked (cannot work at all) | 1 hour | 4 hours |
| **P3 — Medium** | Individual significantly impaired; workaround available | 4 hours | 1 business day |
| **P4 — Low** | Minor inconvenience; software request; general question | 1 business day | 3 business days |

SLAs are measured from the time the ticket is received during business hours. Tickets submitted outside business hours start their SLA at 09:00 on the next business day.

## Priority Examples

| Scenario | Priority |
|---|---|
| Company-wide Slack outage | P1 |
| VPN not connecting — employee cannot access any internal service | P2 |
| Laptop screen flickering but usable | P3 |
| Need access to a new SaaS tool | P4 |
| Security phishing report | P1 |
| New laptop setup on Day 1 | P2 |
| Request for a hardware security key | P4 |

## Ticket Lifecycle

1. **Submit**: create a ticket in Jira Service Management or via Slack (a bot converts #it-help messages to tickets)
2. **Triage**: IT reviews and sets priority within the first-response SLA
3. **In Progress**: IT works the ticket and updates it with progress notes
4. **Resolved**: IT marks resolved and notifies you; the ticket stays open for 48 hours in case you need to reopen
5. **Closed**: automatically closed after 48 hours if no response

## Escalation

If your ticket has not received a response within the SLA window, ping @it-manager in Slack. For repeated SLA misses, contact people@meridianapp.com to flag a systemic issue.

## Knowledge Base

Before submitting a ticket, check the IT Knowledge Base in this portal. Common issues (VPN setup, MFA reset, software installation, password reset) have step-by-step guides that resolve most questions without IT involvement.
