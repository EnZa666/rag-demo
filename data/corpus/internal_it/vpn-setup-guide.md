---
doc_id: it-vpn-setup-guide
title: VPN Setup Guide
corpus: internal_it
category: network
version: "2.3"
effective_date: "2026-01-01"
---

# VPN Setup Guide

## Overview

Meridian uses **GlobalProtect** (Palo Alto Networks) as its VPN client. VPN is required to access internal services including:
- Supabase admin dashboard (direct database access)
- Internal CI/CD dashboards (Buildkite, Argo)
- AWS console (us-east-1 internal resources)
- Backstage developer portal
- Grafana and Datadog dashboards

It is not required for standard work tools (Slack, Google Workspace, GitHub, Figma, Notion).

## Installation

### macOS

1. Download GlobalProtect from the IT Self-Service portal (search "GlobalProtect macOS")
2. Open the `.pkg` file and follow the installer
3. The GlobalProtect icon appears in the menu bar
4. Click the icon → **Connect**
5. Enter the portal address: `vpn.meridianapp.com`
6. Sign in with your @meridianapp.com Google account

### Windows

1. Download GlobalProtect from the IT Self-Service portal (search "GlobalProtect Windows")
2. Run the installer as Administrator
3. Open GlobalProtect from the system tray
4. Enter the portal address: `vpn.meridianapp.com`
5. Sign in with your @meridianapp.com Google account

## Always-On VPN

By default, GlobalProtect uses **split tunnelling**: only traffic to internal resources routes through the VPN; internet traffic goes direct. This is the standard configuration.

If your role requires always-on VPN (security team, compliance, some engineering roles), IT will enable the always-on profile on your account.

## Troubleshooting

| Problem | Fix |
|---|---|
| Cannot connect — authentication fails | Ensure you're using your full @meridianapp.com Google account, not just your username |
| Connected but cannot reach internal service | The service may require an additional network segment; open an IT ticket |
| GlobalProtect disconnects repeatedly | Check your local network: some ISP routers block UDP 4501; switch to TCP in Settings → Connection |
| "Agent tampering detected" error | Your Kolide endpoint agent may need updating; run System Update or open an IT ticket |
| Slow internet while connected | Switch to split-tunnel mode in GlobalProtect settings if you're not already on it |

## Mobile VPN

GlobalProtect is available for iOS and Android. Install from the App Store / Play Store, then connect to `vpn.meridianapp.com` with your company Google account. Mobile VPN is optional; it is required only if you need to access internal services from a mobile device.

## VPN Policy

You must not share VPN credentials or allow others to use your VPN session. VPN access is logged and audited. Unusual usage patterns (e.g. connections from unexpected countries) trigger a security alert.
