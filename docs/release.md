# Public release checklist

This is an engineering checklist for a private installation. No legal opinion, approval, data licence or independent security assessment is included. Keep monetization, advertising, model access and commercial distribution off until each responsible reviewer has signed off.

## Privacy and consumer review

Document the controller, data protection contact, purposes, user rights, complaints route, applicable countries, subprocessors, recipient categories, retention and deletion windows. Proposed bases below are questions for the controller and counsel. Reassess them for the actual service and jurisdiction.

| Data and technology | Purpose and candidate basis to verify | Default duration or action |
|---|---|---|
| Email, password hash, verification token and recovery methods | Account service and protection, contract and security interests | Unverified users expire in 24 hours with delivery housekeeping enabled. Codes expire in 30 minutes. Verified profiles remain until deletion. |
| First-party session cookie and protected session records | Requested login session and security | Seven days or earlier revocation |
| Theme, anonymous stars and consent choice in local storage | Explicitly requested preferences and privacy state | Clear through browser controls. Risk and privacy choice is renewed after one year or on version change. |
| Watchlists, alerts, paper ledger, support, notes and filters | Requested private features and support | Until removal or account deletion. Audit entries and in-app notices expire after 90 days. |
| Consent records, optional sponsor placement, optional analytics | Document choice, verify freely given and granular permission where applicable | Records expire after one year. No third-party analytics script or advertising SDK is bundled. Withdrawal hides placements. |
| Optional model requests and research | User-requested analysis, separate processor and transfer review | Cached responses expire after 90 days. Metering expires after one year. Verify provider training, logging and deletion settings. |
| Transactional email and optional alerts | Account operation and opted-in reminders | Encrypted delivery queue, limited retries, unsubscribe and profile controls |
| Hosted payments, subscription state, referral and invoice totals | Consumer contract, accounting and fraud response | No card fields in this service. Resolve statutory retention, refund evidence and deletion exceptions before billing. |

Review [GDPR](https://eur-lex.europa.eu/eli/reg/2016/679/oj/eng) and [TDDDG § 25](https://www.gesetze-im-internet.de/ttdsg/__25.html) separately. Assess strictly necessary storage and the consequences of rejection. Test registration, granular rejection, withdrawal, export, rectification and erasure in the launch languages. Verify every processor contract, hosting region, onward transfer, adequacy decision or safeguards, deletion confirmation and any required impact assessment. No optional vendor should receive account data simply because an integration is installed.

For suspected breach, restrict access, preserve evidence and record discovery time. Identify affected systems, users, disclosure scope and risks. Escalate promptly to the controller and qualified privacy lead. Assess supervisory notification under Article 33, including its 72-hour timing where applicable, and affected-person communication under Article 34. Document decisions, containment and follow-up. Restrict recovery media and honor erasure after restoration.

## Product and financial review

- Publish the approved operator identity, address, contact and required registration or supervisory information after [DDG § 5](https://www.gesetze-im-internet.de/ddg/__5.html) review. Supply complete bilingual terms, privacy notice, cancellation, refunds, tax and dispute information. Review the customer cancellation flow against [BGB § 312k](https://www.gesetze-im-internet.de/bgb/__312k.html). A hosted portal alone does not establish legal sufficiency.
- Review displayed ratings, issuer coverage, investment horizons, reproducibility, publication dates, corrections, analyst identity, holdings, conflicts, compensation and sponsored content. Consider [MAR](https://eur-lex.europa.eu/eli/reg/2014/596/oj/eng), [Delegated Regulation 2016/958](https://eur-lex.europa.eu/eli/reg_del/2016/958/oj/eng), [ESMA guidance](https://www.esma.europa.eu/press-news/esma-news/requirements-when-posting-investments-recommendations-social-media), [MiFID II](https://eur-lex.europa.eu/eli/dir/2014/65/oj/eng) and [WpIG](https://www.gesetze-im-internet.de/wpig/__2.html). Assess conversational outputs and personalized communications independently. The app has no brokerage, wagers or automated trading.
- Verify rights for each symbol universe, historical storage, quotes, indices, delays, territory, attribution, trademarks, news text, model inputs and user redistribution. Record provider contracts, revocation process and quota limits. Check sponsored financial material independently of editorial review. Keep sponsor text visually labeled and separate from model decisions.
- The risk acknowledgement is versioned and preserves statutory rights. Validate the final wording, disclosures, lawful liability limits, accessibility and warning placement with counsel. Treat other clients as separate release surfaces.

## Deployment gates

Set `APP_ENV=production` only for an approved environment. Store evidence references in `LEGAL_REVIEW`, `SECURITY_REVIEW`, `PENTEST_REVIEW`, `DATA_LICENSE_REVIEW`, `RESTORE_DRILL` and `PRIVACY_REVIEW`. Set `LEGAL_NOTICE` and `RESEARCH_DISCLOSURES` to reviewed operator information, policy references, dated holdings and conflicts. The service renders these as text. Use `python -m research.manage release` to check for missing configuration. The check cannot authenticate external evidence or replace human review. Keep real credentials out of Git.

Commercial controls require both deployment enablement and the relevant approval flags. Independently validate cancellation, invoice download, promotions, trial expiry, fraud response and a payment failure using test mode. Use the same price and product in the hosted checkout and customer portal. Manually reconcile referrals and block self-referral abuse before assigning any benefit. No reward amount or price is assumed.
