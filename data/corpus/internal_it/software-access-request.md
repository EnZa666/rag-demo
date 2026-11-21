---
doc_id: it-software-access-request
title: Software Access Request Policy
corpus: internal_it
category: access
version: "2.3"
effective_date: "2026-01-01"
---

# Software Access Request Policy

## Overview

All software installed on Meridian-managed devices or accessed using a Meridian account must be approved by IT. This policy applies to SaaS tools, desktop applications, browser extensions, CLI tools, SDKs, and any service that handles company data.

## Why We Have This Policy

Unapproved software introduces security risk (data exfiltration, malware, credential theft), compliance risk (data processed outside approved jurisdictions), and cost risk (redundant subscriptions). IT maintains an Approved Software List and reviews requests within 2 business days.

## Standard Access (Pre-Approved Tools)

Tools on the **Approved Software List** (see the `approved-software-list` document in this portal) can be provisioned immediately without a request. For tools with seat-based licences, IT will add your account; for self-serve tools, follow the setup instructions in the portal.

## New Software Request Process

1. **Search first**: Check the Approved Software List. If the tool is listed, follow the standard access flow. If a similar tool already exists in the approved list, you must justify why a new tool is needed.

2. **Submit a request**: Open a ticket in the IT Help Desk portal (Jira Service Management) using the **Software Request** template. Provide:
   - Tool name, vendor, and URL
   - Business justification (what problem does it solve, why now)
   - Number of users who need access
   - Data it will handle (customer data, financial data, source code, PII)
   - Estimated annual cost

3. **IT Review**: IT reviews the request for security (vendor SOC 2 / ISO 27001, data handling, login method), licence compliance, and cost. If the tool handles sensitive data, the review is escalated to Security.

4. **Approval or Rejection**: IT approves, rejects, or proposes an alternative within 2 business days. Approved tools are added to the Approved Software List.

## Prohibited Actions

- Installing unapproved software on company laptops
- Using a personal account to access company data in an unapproved tool
- Creating free trials of SaaS tools with your company email without IT approval
- Sharing company data with AI tools not on the Approved Software List (see the AI Tools section of the Approved Software List)

## Browser Extensions

Browser extensions require IT approval. Extensions with access to all page content are treated as high-risk and require Security review regardless of their listed purpose.
