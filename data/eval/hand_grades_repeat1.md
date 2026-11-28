# Hand grades: judged --repeat 1 run (blind)

Source: `data/eval/eval_results_judged_repeat1.json`. Judge verdicts are deliberately left out of this file.

Rubric (same as the judge):

- **correct**: has every key fact of the gold answer that bears on the question, and contradicts nothing.
- **partial**: contradicts nothing, but misses at least one key fact.
- **incorrect**: contradicts the gold answer, answers a different question, or misses the main point.
- Don't judge citations, style, or extra details that don't contradict the gold answer.

Write your verdict on each `My verdict:` line. Add a short reason if it isn't `correct`.

---

## cs-01

**Question:** What is Meridian Labs' refund policy for annual subscriptions?

**Gold answer:**

> Annual subscriptions are eligible for a prorated refund for unused months using the formula: Refund = (Annual amount paid) × (months remaining ÷ 12). Partial months are not refunded. The minimum is one full remaining month; cancellations with fewer than 30 days remaining are not eligible. To request a refund email support@meridianapp.com with subject line 'Refund Request — [Workspace Name]' and the invoice number. Meridian processes requests within 3 business days; approved refunds are credited to the original payment method within 5–7 additional business days.

**Agent answer:**

> ## Refund Policy for Annual Subscriptions
> 
> Annual subscriptions paid upfront are eligible for a **prorated refund for unused months**. Meridian calculates it as:
> 
> > **Refund = (Annual amount paid) × (months remaining ÷ 12)**
> 
> Key details:
> 
> - **Months are counted** from the cancellation date to the subscription anniversary.
> - **Partial months are not refunded.**
> - The **minimum refund is one full remaining month** — cancellations with fewer than 30 days remaining are **not eligible** for a refund.
> 
> ### How to request a refund
> 
> 1. Email **support@meridianapp.com** from the billing contact address.
> 2. Use the subject line **"Refund Request — [Workspace Name]"**.
> 3. Include your **invoice number**.
> 
> Meridian processes refund requests within **3 business days**, and approved refunds are credited to the original payment method within **5–7 additional business days**, depending on your bank.

My verdict: correct

Reason: 

---

## cs-02

**Question:** How do I reset my account password?

**Gold answer:**

> If locked out: click 'Forgot password?' on the login page; the reset link expires in 30 minutes; check spam if the email does not arrive within 5 minutes. Google-SSO users must use 'Continue with Google'; SSO users must log in through their identity provider. If already logged in: Profile → Personal Settings → Security → Change Password; confirm current password; all other active sessions are signed out automatically.

**Agent answer:**

> To reset your password, click **Forgot password?** on the login page. The reset link expires in **30 minutes**. If the email doesn’t arrive within **5 minutes**, check your spam folder.
> 
> If your company uses SSO, direct email/password login is disabled—log in through your identity provider and contact your IT administrator if SSO isn’t working.
> 
> If you’re already logged in and want to change your password, go to **Profile → Personal Settings → Security → Change Password**. You’ll need to confirm your current password, and all other active sessions will be signed out automatically.

My verdict: incorrect

Reason: it fabricated parts of the second sentence, and missed key terms i.e. Google SSO

---

## cs-03

**Question:** What payment methods are accepted?

**Gold answer:**

> Meridian accepts credit or debit cards (Visa, Mastercard, Amex) and bank accounts via ACH (US only). Payment methods are managed at Settings → Billing → Payment Methods. The card marked as default is charged at the next billing date.

**Agent answer:**

> According to the billing FAQ, you can add a **credit or debit card (Visa, Mastercard, Amex)** or a **bank account via ACH (US only)**. This is done under **Settings → Billing → Payment Methods**, where you can also mark a card as default for your next billing date.
> 
> Note that adding a new payment method does not automatically remove old ones — those need to be deleted manually if they're no longer needed.

My verdict: partial

Reason: the last sentence is not in the gold answer

---

## cs-04

**Question:** What uptime guarantee does Meridian Labs offer in its SLA?

**Gold answer:**

> SLA uptime targets: Professional plan — 99.5% monthly uptime; Enterprise plan — 99.9% monthly uptime. Free and Starter plans are not covered by an SLA. Uptime excludes scheduled maintenance windows posted at least 48 hours in advance. If uptime falls below target, eligible customers may request service credits (10%–50% of monthly fee depending on severity) within 30 days of the affected month.

**Agent answer:**

> Meridian’s SLA specifies monthly uptime targets of **99.5% for Professional** and **99.9% for Enterprise**. Uptime is measured as the percentage of minutes in a calendar month during which the Meridian API and web application are available. Scheduled maintenance windows posted at least 48 hours in advance are excluded from uptime calculations.

My verdict: partial

Reason: missing key facts i.e. requesting service credits

---

## cs-05

**Question:** How do I cancel my subscription?

**Gold answer:**

> The documentation does not describe how to cancel a subscription, so the user should contact Meridian support for the steps. What is documented is the effect of cancelling: on a monthly plan, the plan stays active until the end of the current billing cycle and no partial refund is issued. On an annual plan, the user gets a prorated refund for unused full months, calculated as annual amount paid × (months remaining ÷ 12); cancellations with fewer than 30 days remaining get no refund. Refunds are requested by emailing support@meridianapp.com with the subject 'Refund Request — [Workspace Name]' and the invoice number.

**Agent answer:**

> The provided passages don't include a step-by-step procedure for canceling a subscription, so I can't give you exact cancellation instructions from these documents.
> 
> Here's what the passages do say that's related:
> 
> - **Changing your plan:** You can upgrade or downgrade at any time from **Settings → Billing → Plan**. Downgrades take effect at the end of the current billing cycle. (This is the plan-change path, not an explicit cancellation path.)
> - **If you cancel mid-cycle (monthly plan):** Your plan remains active until the end of that cycle, and no partial refund is issued for a cycle already begun.
> - **If you cancel an annual plan:** You may be eligible for a prorated refund for unused months, calculated as (Annual amount paid) × (months remaining ÷ 12). Partial months aren't refunded, and cancellations with fewer than 30 days remaining aren't eligible for a refund.
> 
> For the actual cancellation steps, you'd likely need to check the Billing settings in your account or contact support — but that isn't documented in the passages I have.

My verdict: partial

Reason: missed how to request refunds

---

## hr-01

**Question:** How many vacation days do full-time employees receive per year?

**Gold answer:**

> Meridian operates an unlimited PTO policy for all full-time employees — there is no accrual, no cap, and no payout of unused vacation at termination. The minimum expected is 15 days per year, excluding public holidays. Managers check in with employees who have taken fewer than 10 days by October each year. Leave is requested in Rippling, at least 5 business days in advance for leave of 3 or more days.

**Agent answer:**

> Full-time employees are on an **unlimited PTO** policy, so there is no fixed number of vacation days and no accrual or cap. The minimum expected time off is **15 days per year**, excluding public holidays.

My verdict: partial

Reason: missing facts on advanced notice

---

## hr-02

**Question:** What is the process for requesting parental leave?

**Gold answer:**

> Notify People Ops at least 8 weeks before the expected leave start date. Primary caregiver leave is 16 weeks fully paid; secondary caregiver leave is 6 weeks fully paid. Employees must have been employed for at least 6 months for full pay; employees with 3–6 months receive 8 weeks paid. Leave begins on the birth or placement date and can be taken in a single block or split with manager approval.

**Agent answer:**

> To request parental leave, notify People Ops at least **8 weeks before** your expected leave start date. Parental leave begins on the child’s birth or placement date and can be taken in a single block or split with manager approval.

My verdict: partial

Reason: missed key facts like secondary caregiver and minimum service before being eligible

---

## hr-03

**Question:** What health insurance options are available to employees?

**Gold answer:**

> US employees: medical through Aetna, dental and vision through MetLife. Meridian covers 100% of employee premiums and 75% of dependent premiums. Coverage begins the first day of the month following the start date. Enrolment via Rippling; open enrolment each November. UK employees: private medical through Bupa (Meridian Standard plan), premiums fully covered, dental and vision included.

**Agent answer:**

> Health insurance options depend on location:
> 
> - **US employees:** Medical coverage is administered through Aetna; dental and vision coverage through MetLife. Meridian covers 100% of employee premiums and 75% of dependent premiums. Coverage begins on the first day of the month following your start date. Enrollment is through Rippling, with changes allowed during November open enrollment or after a qualifying life event.
> - **UK employees:** Private medical insurance is provided through Bupa under the Meridian Standard plan. Premiums are fully covered, and dental and vision coverage are included. NHS entitlements are unaffected.

My verdict: correct

Reason: 

---

## hr-04

**Question:** How does the performance review cycle work?

**Gold answer:**

> Two cycles per year: mid-year review in July (developmental only, no pay changes) and annual review in January (triggers compensation changes effective 1 February). Employees who joined within 90 days before a cycle are excluded and have their first review in the following one. Five steps: (1) self-assessment in Rippling, (2) peer feedback from 3–5 nominated peers, (3) manager assessment calibrated with their manager, (4) calibration by People Ops and senior leadership, (5) review conversation where the employee sees the written assessment beforehand. Ratings: Exceptional, Strong, Developing, Needs Improvement.

**Agent answer:**

> ## Performance Review Cycle at Meridian Labs
> 
> **Cadence:** Meridian runs **two review cycles per year** — a mid-year review in July and an annual review in January. New employees who joined within the 90 days before a cycle are excluded from that cycle and have their first review in the following one.
> 
> **The Process (5 steps):**
> 
> 1. **Self-assessment (1 week):** You complete a self-assessment form in Rippling covering your impact over the period and your development areas. Note that this isn't a summary of tasks completed — it's an assessment of outcomes and growth.
> 2. **Peer feedback (1 week):** You nominate 3–5 peers for feedback. Their input goes to your manager and is summarised (not quoted verbatim) in the review conversation. Peers are asked to give specific, honest, and kind feedback.
> 3. **Manager assessment (1 week):** Your manager writes an assessment of you, calibrated with their own manager to ensure consistency across teams.
> 4. **Calibration (internal):** People Ops and senior leadership review assessments across teams to prevent rating inflation and ensure equity.
> 5. **Review conversation:** You meet with your manager to discuss the review. You see your manager's written assessment **before** the meeting.
> 
> **What's assessed:** Two dimensions — **Impact** (what you delivered against your goals and the difference it made) and **Behaviours** (how you work with others, relative to Meridian's values).
> 
> **Compensation:** Only the **annual review** (January) drives pay changes, with adjustments effective **1 February** and communicated via Rippling offer letters. Merit increases, promotions, and equity refreshes all flow through this process. The mid-year review is developmental and does not trigger pay changes.

My verdict: partial

Reason: timelines were add but without any proof

---

## hr-05

**Question:** What is the company's remote work policy?

**Gold answer:**

> Meridian is remote-first; all employees may work from home and no roles are office-based. Employees may work from any location within their home country without prior approval. Working from another country requires 30 days' advance approval from People Ops and the manager. Short-term international travel for work is permitted up to 30 consecutive days per trip. Meridian provides a laptop and reimburses up to $60/£50 per month for internet and phone. Employees must respond to Slack messages within 4 hours during their local business day.

**Agent answer:**

> Meridian Labs is remote-first: all employees may work from home as their primary working arrangement, and there is no requirement to work from a Meridian office unless a role is explicitly designated office-based—currently, none are.
> 
> The company is also async-first: there are no mandatory core hours except team meetings scheduled within your team’s agreed overlap window. Full-time employees should be reachable within 4 hours during their local business day on working days, and if you’ll be unavailable for more than 2 hours during your normal working day, you should set your Slack status and notify your manager.

My verdict: partial

Reason: thinks there are office based roles when there are not, fabrication, i.e. away for more than 2hrs...

---

## it-01

**Question:** How do I connect to the corporate VPN?

**Gold answer:**

> Meridian uses GlobalProtect (Palo Alto Networks). Portal address: vpn.meridianapp.com. Authenticate with your @meridianapp.com Google account. macOS: download from IT Self-Service portal, install the .pkg, click the menu bar icon → Connect. Windows: download from IT Self-Service portal, run as Administrator, open from system tray. Default configuration is split tunnelling (only internal traffic routes through VPN). VPN is required for internal services (Supabase admin, Buildkite, Argo, AWS console, Backstage, Grafana, Datadog) and is mandatory on public Wi-Fi; not required for Slack, Google Workspace, GitHub, Figma, Notion.

**Agent answer:**

> ## Connecting to the Corporate VPN (GlobalProtect)
> 
> Meridian uses **GlobalProtect** (Palo Alto Networks) as its VPN client.
> 
> ### macOS
> 1. Download GlobalProtect from the IT Self-Service portal (search "GlobalProtect macOS")
> 2. Open the `.pkg` file and follow the installer
> 3. The GlobalProtect icon appears in the menu bar
> 4. Click the icon → **Connect**
> 5. Enter the portal address: `vpn.meridianapp.com`
> 6. Sign in with your @meridianapp.com Google account
> 
> ### Windows
> 1. Download GlobalProtect from the IT Self-Service portal (search "GlobalProtect Windows")
> 2. Run the installer as Administrator
> 3. Open GlobalProtect from the system tray
> 4. Enter the portal address: `vpn.meridianapp.com`
> 5. Sign in with your @meridianapp.com Google account
> 
> ### Mobile (optional)
> Install from the App Store / Play Store, then connect to `vpn.meridianapp.com` with your company Google account. Mobile VPN is only required if you need to access internal services from a mobile device.
> 
> ### Good to know
> - **What VPN is for:** Internal services such as the Supabase admin dashboard, internal CI/CD dashboards (Buildkite, Argo), AWS console (us-east-1 internal resources), Backstage, and Grafana/Datadog. It's *not* required for Slack, Google Workspace, GitHub, Figma, or Notion.
> - **Public Wi-Fi:** Allowed **only with GlobalProtect VPN active** — never connect to company services over public Wi-Fi without VPN. If you can't connect the VPN, use your phone as a mobile hotspot instead.
> - **Split tunnelling** is the default: only traffic to internal resources routes through the VPN; regular internet traffic goes direct.

My verdict: correct

Reason: adds additional info and slightly misleading with the wording sign in with you, should be use your authenticator

---

## it-02

**Question:** What is the process for requesting new software licenses?

**Gold answer:**

> First check the Approved Software List. If the tool is listed, follow standard access flow (no request needed). If not: submit a ticket in Jira Service Management using the Software Request template, including tool name/vendor/URL, business justification, number of users, data types it will handle, and estimated annual cost. IT reviews within 2 business days. If sensitive data is involved, the request is escalated to Security. Approved tools are added to the Approved Software List.

**Agent answer:**

> To request new software, follow the New Software Request Process:
> 
> 1. **Search first.** Check the Approved Software List. If the tool is already listed, use the standard access flow instead. If a similar tool already exists on the list, you must justify why a new tool is needed.
> 
> 2. **Submit a request.** Open a ticket in the IT Help Desk portal (Jira Service Management) using the **Software Request** template. Include:
>    - Tool name, vendor, and URL
>    - Business justification (what problem it solves, why now)
>    - Number of users who need access
>    - Data it will handle (customer data, financial data, source code, PII)
>    - Estimated annual cost
> 
> 3. **IT Review.** IT reviews the request for security (vendor SOC 2 / ISO 27001, data handling, login method), licence compliance, and cost. Requests involving sensitive data are escalated to Security.
> 
> 4. **Approval or Rejection.** IT approves, rejects, or proposes an alternative within 2 business days. Approved tools are added to the Approved Software List.
> 
> Note: tools already on the Approved Software List can be provisioned immediately without a request.

My verdict: correct

Reason: though embelishes

---

## it-03

**Question:** How do I set up multi-factor authentication?

**Gold answer:**

> MFA is mandatory on Google Workspace, GitHub, AWS Console, Rippling, Slack, and 1Password. Recommended method: YubiKey 5 (request from IT via ticket). For TOTP apps use 1Password (built-in) or Authy — not Google Authenticator (no backup). Google Workspace accepts hardware key or Google Prompt; GitHub and AWS accept hardware key or TOTP app; Rippling and Slack inherit MFA from Google SSO. 1Password requires biometric or hardware key.

**Agent answer:**

> MFA is mandatory for Meridian accounts. To set it up:
> 
> 1. **Submit an IT ticket to request a YubiKey 5** if you want the recommended primary MFA method. YubiKeys are phishing-resistant; TOTP apps are not.
> 2. Use the required MFA method for each service:
>    - **Google Workspace:** Hardware key (YubiKey) or Google Prompt
>    - **GitHub:** Hardware key (YubiKey) or TOTP app
>    - **AWS Console:** Hardware key (YubiKey) or TOTP app
>    - **Rippling:** Google SSO, so MFA is inherited
>    - **Slack:** Google SSO, so MFA is inherited
>    - **1Password:** Biometric or hardware key
> 3. If you use a TOTP app, use **1Password’s built-in TOTP** or **Authy**. Do **not** use Google Authenticator because it has no backup.

My verdict: correct

Reason: 

---

## it-04

**Question:** What are the approved cloud storage solutions?

**Gold answer:**

> For work files: Google Drive (via Google Workspace, auto-provisioned), Notion (IT provisions), and GitHub are the approved locations. The backup-recovery-policy explicitly states employees must use Google Drive, Notion, or GitHub for all work files, not laptops. The data-classification-guide specifies that Restricted data must be stored in Supabase, Google Drive (with access controls), or 1Password. Personal cloud storage (personal NAS, personal cloud storage services) is prohibited by the acceptable-use-policy. No third-party cloud storage service (e.g. Dropbox, OneDrive, Box, iCloud) is on the Approved Software List.

**Agent answer:**

> The approved cloud storage solutions are:
> 
> - **Google Drive (Google Workspace)** — default storage for work files and documents; Restricted data only with access controls. Auto-provisioned.
> - **Notion** — docs, wikis, and project records; Confidential data only on team-restricted pages. IT provisions.
> - **GitHub Enterprise** — source code and non-secret configuration. IT provisions.
> 
> Personal cloud storage (such as personal Dropbox, OneDrive, iCloud, Box, or a personal Google account) and personal NAS devices are **not approved** for Meridian data.

My verdict: correct

Reason: 

---

## it-05

**Question:** How do I report a security incident?

**Gold answer:**

> Contact security@meridianapp.com or message @security-team in Slack immediately. Do not delay to investigate yourself. Include: what you observed and when, which systems or data may be affected, what you have already done. For a potential data breach involving customer PII, also notify your manager and the VP Engineering immediately — do not wait for security to respond first. For phishing emails: forward to security@meridianapp.com and delete; do not click links. Report suspicious Slack messages to @security-team.

**Agent answer:**

> ## Reporting a Security Incident
> 
> **Report immediately** — do not delay to investigate it yourself; time is critical.
> 
> **Contact either:**
> - Email: **security@meridianapp.com**
> - Slack: **@security-team**
> 
> **Include in your report:**
> - What you observed and when
> - Which systems or data may be affected
> - What you have already done (e.g., changed your password)
> 
> ### Special case: potential data breach involving customer PII
> Also notify **your manager and the VP Engineering immediately** — do not wait for security to respond first.
> 
> ### If it's phishing
> Forward the phishing email to security@meridianapp.com and then delete it. Do not click links or download attachments. Report suspicious Slack messages to @security-team. If you already clicked a link before realizing it was phishing, report it immediately — do not wait.
> 
> ### What counts as a security incident
> Any event that may have compromised the confidentiality, integrity, or availability of Meridian systems or data — for example: suspected phishing or credential compromise, unusual account activity (unexpected country login, unexpected OAuth grants), malware or ransomware on a device, accidental exposure of customer data (wrong recipient, public S3 bucket), an exploited vulnerability in production, or insider threat/data exfiltration.

My verdict: correct

Reason: 
