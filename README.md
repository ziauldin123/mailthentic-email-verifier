# Email Verifier & Validator: Bulk Email Verification

Verify and validate email addresses in bulk before you send. Paste a list, run it, and get a clear verdict for every address: **deliverable, risky, catch-all, invalid or unknown**, plus a plain recommendation (*Safe to Send, Likely Safe, Use with Caution, Do Not Send, Re-verify*) you can filter on.

Verification runs on [Mailthentic](https://mailthentic.com/?utm_source=apify&utm_medium=referral&utm_campaign=email-verifier-validator), the #1 email verification tool, 99.4% accurate.

## What does Email Verifier & Validator do?

For each email address it checks:

- **Syntax**: is the address well formed?
- **Domain and MX records**: can the domain receive email at all?
- **SMTP mailbox check**: does the mail server accept this mailbox?
- **Catch-all detection**: does the domain accept every address, so the mailbox can't be confirmed?
- **SPF and DMARC**: is the domain set up to send and receive mail properly?
- **Email provider**: Google Workspace, Microsoft 365, custom servers and more.

Then it gives one plain answer per email, a confidence score and the reason behind it.

## Why verify emails before sending?

- **Lower your bounce rate** and protect your sender reputation.
- **Keep cold email and newsletters out of spam**, because high bounce rates hurt deliverability.
- **Stop paying for dead contacts** in your CRM, ESP or outreach tool.
- **Clean scraped leads** from Google Maps, LinkedIn or any other Apify scraper before you use them.

## How to verify emails in bulk

1. Click **Try for free**.
2. Paste your email addresses into **Email addresses**, one per line.
3. Click **Start**.
4. Download the results as CSV, Excel or JSON, or get them through the Apify API.

Duplicates are removed automatically, so you only pay once per unique email.

## How much does it cost?

**$0.80 per 1,000 emails** ($0.0008 per email), pay per result. You are charged only for emails that got a clear answer. These are free:

- inputs that aren't email addresses (returned as *Not checked*),
- `unknown` results, where the mail server gave no clear answer,
- duplicates.

Set a maximum cost per run in Apify, and the Actor verifies only as many emails as that budget covers.

## Input example

```json
{
    "emails": [
        "john@example.com",
        "sales@company.com",
        "jane.doe@gmail.com"
    ]
}
```

## Output example

```json
{
    "email": "john@example.com",
    "result": "Deliverable (Confirmed)",
    "status": "deliverable_confirmed",
    "safe_to_send": "Safe to Send",
    "confidence_score": 95,
    "is_catch_all": false,
    "mailbox_confirmed": true,
    "syntax_valid": true,
    "mx_found": true,
    "mx_provider": "custom_smtp",
    "spf_present": true,
    "dmarc_present": true,
    "domain": "example.com",
    "reason": "Mailbox confirmed via SMTP."
}
```

### Result statuses

| Status | Meaning |
|---|---|
| `deliverable_confirmed` | The server accepted the mailbox and rejected a made-up address on the same domain. Strongest evidence. |
| `deliverable_unconfirmed` | The server accepted the address, but the mailbox can't be fully confirmed (common on Google Workspace and Microsoft 365). |
| `risky_catch_all` | The domain accepts every address, so this mailbox can't be confirmed. Send with care. |
| `invalid`, `invalid_domain`, `invalid_syntax` | The address will bounce. Remove it. |
| `unknown` | The server didn't give a clear answer. Re-check later. Not charged. |

## Use it with other Actors and tools

- Chain it after any lead scraper to keep only verified emails.
- Call it from **Make, Zapier, n8n** or your own code through the Apify API.
- Use it from AI agents through the **Apify MCP server**.

## Need more volume, an API or a dashboard?

For large lists, a REST API, CRM exports and built-in cold email outreach, use [Mailthentic](https://mailthentic.com/?utm_source=apify&utm_medium=referral&utm_campaign=email-verifier-validator) directly.

## FAQ

**Is email verification legal?**
Yes. The Actor only checks whether an address can receive mail. It never sends an email to the address.

**Can it confirm catch-all emails?**
No tool can confirm a mailbox on a catch-all domain with certainty. These come back as `risky_catch_all` so you can decide how to handle them.

**How fast is it?**
Most lists of a few thousand emails finish in minutes. Slow mail servers can take longer.

**Need help or a feature?**
Open an issue on this Actor's **Issues** tab and we'll reply.
