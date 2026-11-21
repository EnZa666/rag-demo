---
doc_id: it-network-access-policy
title: Network Access Policy
corpus: internal_it
category: network
version: "2.2"
effective_date: "2026-01-01"
---

# Network Access Policy

## Network Segments

Meridian's internal network is segmented by risk level. Employees interact primarily with the following:

| Segment | Access Method | Purpose |
|---|---|---|
| **Internet** | Direct from device | Public internet traffic |
| **Corporate VPN** | GlobalProtect | Access to internal services |
| **Internal Services** | Via VPN | Supabase admin, CI/CD, AWS console |
| **Production** | Break-glass only (on-call) | Live customer environment |

The production segment is not accessible via standard VPN. Break-glass access to production requires PagerDuty on-call status and is logged in full.

## Office Networks (San Francisco, London)

The offices provide wired Ethernet (1 Gbps) and Wi-Fi. The Wi-Fi SSID is `Meridian-Office-5G`. Connect with your company Google account (WPA3-Enterprise). Guest Wi-Fi is on a separate SSID (`Meridian-Guest`) with no access to internal services.

Connecting to the office network does not replace VPN — GlobalProtect is required even on the office network to access internal services. The office network provides a reliable connection; it does not change the access model.

## Home and Remote Networks

Employees are responsible for securing their home network. Minimum recommendations:
- WPA3 or WPA2 Wi-Fi encryption (WEP is not acceptable)
- Router firmware up to date
- Guest network for IoT devices (keep company laptop on the primary network)

Meridian reimburses internet costs but does not manage personal router configurations.

## Public Wi-Fi

Using public Wi-Fi (coffee shops, airports, hotels) is permitted **only with GlobalProtect VPN active**. Never connect to company services over public Wi-Fi without VPN. If you cannot connect VPN, use your phone as a mobile hotspot instead.

## Network Monitoring

Meridian monitors network traffic for security threats. This monitoring applies to:
- Traffic through the corporate VPN
- DNS queries from managed devices (even without VPN, via the Kolide DNS resolver)
- Traffic within the AWS VPC

Monitoring is for security purposes only. IT does not monitor personal network traffic on personal devices.

## Firewall and Ports

Outbound access from managed devices is unrestricted (employees may access any website). Inbound connections to managed devices are blocked by the GlobalProtect firewall profile. If you run a local service (e.g., a development server on port 3000) that needs to be reachable from another device, use a tunnelling tool like `ngrok` (approved for dev use; see the Approved Software List) or coordinate with IT.
