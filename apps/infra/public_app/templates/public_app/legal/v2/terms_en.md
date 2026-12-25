# SciTeX Cloud Terms of Use

Last updated: {{ updated_en }}

Wording of Article 11 made clearer on December 25, 2026.

These Terms of Use (the "Terms") set out the conditions for using SciTeX Cloud, including the scitex.ai website, API, CLI, MCP, SDK and related services (the "Service"), provided by {{ company_name }} (SciTeX Inc., "we", "us"). This English version of these Terms is the governing version; the Japanese version is a translation for reference (Article 22).

## Article 1 (Scope and agreement) {#agreement}

1. These Terms apply to the agreement between us and every person who uses the Service ("you") concerning its use (the "Agreement").
2. By registering an account, issuing an API key or using the Service, you agree to these Terms. If you use the Service on behalf of a company or other organisation, you represent that you are authorised to agree on its behalf.
3. The pricing page, the Specified Commercial Transactions Act disclosure, the Privacy Policy and any other rules we post on the Service form part of these Terms. Where such a specific rule conflicts with these Terms, the specific rule prevails.

## Article 2 (Operator) {#operator}

- Name: {{ company_name }} (SciTeX Inc.)
- Representative: {{ company_representative }}
- Address: {{ company_address }}
- Contact: {{ contact_email }}

## Article 3 (Changes to these Terms) {#changes}

1. We may change these Terms in accordance with Article 548-4 of the Civil Code of Japan. We will announce the new text and its effective date on the Service before it takes effect. Changes that are unfavourable to you will be announced at least 30 days before they take effect and also sent to your registered email address.
2. Price increases for paid plans will be notified at least 30 days before they take effect and apply from the first billing period that starts on or after the effective date. You may cancel before the effective date.

## Article 4 (Accounts) {#accounts}

1. Register with true and accurate information and keep it up to date.
2. One Free plan account per person. You may not create several accounts to multiply the free allowance.
3. Minors must have the consent of a parent or legal guardian to use the Service.
4. You are responsible for keeping your password, API keys and other credentials safe.

## Article 5 (Use through scripts and AI agents) {#automation}

1. We welcome use of the Service through scripts, programs, AI agents and other automated means. The API, CLI, MCP and SDK exist for this purpose.
2. Actions taken with your account or with an API key you issued, including actions taken by AI agents or scripts you run, are treated as your own actions, and you pay the charges they incur. This does not apply to misuse by a third party that is caused by a reason attributable to us.
3. Do not disclose your API keys to others. If a key is leaked, or may have been, revoke it at once and tell us. We may revoke a key we suspect has been leaked.
4. Calls made without an API key ("keyless" calls) are limited per IP address to {% if anon_per_minute %}{{ anon_per_minute }} per minute{% if anon_per_hour or anon_per_day %} and {% endif %}{% endif %}{% if anon_per_hour %}{{ anon_per_hour }} per hour{% if anon_per_day %} and {% endif %}{% endif %}{% if anon_per_day %}{{ anon_per_day }} per day{% endif %}. Calls made with an API key are also subject to call-rate and concurrency limits that depend on your plan.
5. Do not circumvent call-rate limits, storage limits, spending caps, free allowances or any other usage limits ("Usage Limits"). Using several accounts, API keys or IP addresses to exceed a Usage Limit counts as circumvention.

## Article 6 (Acceptable use) {#acceptable-use}

When using the Service, you must not:

1. break the law or public order, or engage in conduct connected with a crime;
2. attack the Service or any third party's systems, including denial of service, placing excessive load, unauthorised access, and vulnerability scanning or penetration testing without our permission;
3. access other users' data, accounts or compute resources without authorisation, or bypass the separation between users;
4. circumvent the Usage Limits in Article 5(5);
5. distribute malware, send spam, phish, mine cryptocurrency, or otherwise consume compute resources for purposes unrelated to the Service;
6. infringe the intellectual property, privacy, reputation or other rights of others;
7. impersonate another person or register with false information;
8. collect or use other users' personal information obtained through the Service without their consent; or
9. engage in any other conduct that disrupts the operation of the Service and that we have specifically described on the Service in advance.

If you find a vulnerability in the Service, please do not exploit it; report it to {{ contact_email }}. We welcome good-faith reports.

## Article 7 (Your content) {#user-content}

1. You keep all rights to the data, code, documents and other content you upload to or create on the Service ("User Content").
2. You grant us, free of charge, the right to copy, store, process and transmit User Content to the extent needed to provide, maintain and protect the Service (including backups, incident response and investigation of misuse). Content you set to public is shown to other users and third parties according to that setting.
3. You warrant that you have the rights needed to grant the licence in this Article.
4. Where required by law, where content may breach Article 6, or where a third party claims that its rights are infringed, we may review User Content, make it private or remove it to the extent necessary.

## Article 8 (Plans and charges) {#plans}

All prices are shown in US dollars{% if tax_included %}, tax included{% endif %}, and charged in US dollars. Any amount in yen is set by your card issuer's exchange rate at the time of payment, and your card issuer may charge a fee. The prices and metered rates are listed on the [pricing page]({% url 'public_app:pricing' %}) and in the [Specified Commercial Transactions Act disclosure]({% url 'public_app:tokushoho' %}).

### 8.1 Free plan ({{ free.name }}) {#plan-free}

1. No card is required.
2. It includes {{ free.storage_gb }} GB of storage and {{ free.credit }} of usage credit each month. The monthly free credit does not roll over.
3. Usage beyond the free credit is paid from purchased credit (8.3). When the balance reaches zero, paid processing stops; the balance never goes below zero.
4. The free usage we pay for has a monthly limit of {{ free_budget }} across the whole Service. When it is reached, free compute pauses until the end of the month (UTC) and resumes the next month. Stored data stays viewable and downloadable in the meantime. Usage paid from purchased credit is not affected.

### 8.2 Paid plans {#plan-paid}

{% for plan in paid_plans %}- **{{ plan.name }}**: {{ plan.price }} per month{% if tax_included %} (tax included){% endif %}. Includes {{ plan.storage_gb }} GB of storage and {{ plan.credit }} of usage credit each month. The first {{ plan.trial_days }} days are free. The monthly cap on usage beyond the included credit defaults to {{ plan.cap_default }} and can be set up to {{ plan.cap_max }}.{% if plan.academic %} For people affiliated with a university or research institution (students, graduate students, faculty and researchers), verified by their institutional email address.{% endif %}
{% endfor %}
1. A credit card is required to subscribe.
2. If you cancel during the free period, you are not charged. If you do not cancel before the free period ends, the paid monthly subscription starts on the day the free period ends and the first monthly fee is charged to your card. The subscription then renews automatically on the same day each month, and each month's fee is charged in advance, until you cancel.
3. You can cancel at any time in your account's billing settings or by emailing {{ contact_email }}. Cancelling stops the next renewal; you can keep using the plan until the end of the period you have paid for. There are no pro-rata refunds.
4. Usage beyond the included credit is charged at the metered rates on the pricing page and added to the next bill. It is limited by a monthly cap that you set within the range above; when the cap is reached, further metered processing stops. Work already running continues for up to {{ running_grace_minutes }} minutes after the notice, and that time is charged.
5. The monthly included credit does not roll over.
6. If a payment fails, we will email you. If payment is not confirmed within {{ payment_grace_days }} days, we may restrict paid features.
7. If you stop meeting the conditions of the academic plan, we may, after notifying you, ask you to move to the general plan.

### 8.3 Prepaid credit {#credit}

1. You can buy usage credit in packs of {% for pack in packs %}{{ pack }}{% if not forloop.last %}, {% endif %}{% endfor %}{% if tax_included %} (tax included){% endif %}.{% if packs_credit_equals_price %} Each pack gives credit equal to its price.{% endif %} Credit is added to your balance as soon as payment completes.
2. Charges are taken from the free credit and the plan's included credit first, then from purchased credit.{% if compile_fee %} The PDF compile API uses {{ compile_fee }} of credit for each accepted compile.{% endif %}{% if search_fee %} Web search: {{ search_fee }} of credit per successful search; failed searches are free. With your own Brave Search key there is no search fee.{% endif %}
3. Purchased credit does not expire. It can be used only for charges of the Service and cannot be transferred to anyone else or exchanged for cash.
4. Purchased credit is not refundable, except where the law requires a refund.
5. Deleting your account forfeits any unused credit. Please check your balance before deleting your account.
6. If we find a fraudulent payment or a chargeback, we may cancel the credit concerned or suspend the account.

### 8.4 Payment {#payment}

Card payments are processed by our payment processor, Stripe. We do not store card numbers.

## Article 9 (Beta) {#beta}

1. The Service is in beta. Features, specifications and Usage Limit values may change as we improve the Service. Changes affecting prices follow Article 3.
2. During the beta there is no contractual guarantee (SLA) of availability or data durability. Keep your own backup of important data. Temporary ("hot") storage is not intended for permanent storage.
3. Support is provided on a reasonable-effort basis.

## Article 10 (Third-party services and AI models) {#third-party}

1. When you use the Service's AI features (chat, writing assistance, agents and similar), the content being processed is sent to the AI model provider configured for that feature (or, if you configured your own API key, to that provider). That provider's terms of use and privacy policy govern its processing.
2. The terms of any external service connected to the Service (such as GitHub) apply to your use of that service.
3. For highly confidential data, or data that must not be sent outside your organisation, do not use the AI features, or run the self-hosted edition of SciTeX in your own environment.
4. Use the results of a web search only for the work they were shown for. You may not store them in bulk, redistribute or sell them, or use them to train AI models. Keep a page you need as a source instead.

## Article 11 (Changes, interruptions and ending the Service) {#service-availability}

1. We may interrupt all or part of the Service for maintenance, failures, security emergencies or other unavoidable reasons. Planned maintenance will be announced in advance where reasonably possible; we may also carry out maintenance without prior notice. Current status is published on the [status page]({% url 'public_app:public-status' %}).
2. We may change or end all or part of the Service. If we decide to end the Service, we will tell you as soon as we reasonably can, on the Service and by email, and at least 30 days in advance, and we will give you time to export your data. Only where this is impossible, for example in a security emergency, may the notice be shorter. During an incident we may have to stop the Service without notice. The [status page](https://status.scitex.ai/) shows the current state and the record of past availability.
3. If the Service ends, unused purchased credit expires on the end date and is not refunded, except where the law (including the Payment Services Act of Japan) requires a refund, in which case we will refund it accordingly.

## Article 12 (Suspension and termination) {#suspension}

1. We may suspend all or part of the use of an account or API key, after notifying you (or, in an emergency, notifying you afterwards), if:
    1. you breach these Terms, or are highly likely to;
    2. you fail to pay charges;
    3. your registration information is false;
    4. your account or API key may be being misused;
    5. there is an urgent need to protect the Service or other users; or
    6. Article 16 applies.
2. If the breach is serious, or is not remedied within a reasonable period after we ask you to remedy it, we may terminate the Agreement.
3. You may end the Agreement at any time by deleting your account. Cancel any paid plan as described in 8.2.
4. After your account is deleted or the Agreement ends, User Content is deleted after the period stated in the Privacy Policy.

## Article 13 (Warranties) {#warranty}

1. The Service is provided in the state in which it is offered. We do not guarantee that the Service will be uninterrupted or error-free, fit for a particular purpose, or that computed results are correct. This does not apply where we act intentionally or with gross negligence, or where the law does not allow a warranty to be excluded.
2. We take reasonable security measures but do not guarantee complete security. We hold no third-party information-security certification (such as ISO/IEC 27001).

## Article 14 (Liability) {#limitation-of-liability}

1. We compensate you, in accordance with this Article, for damage caused to you in connection with the Service by a reason attributable to us.
2. If we act intentionally or with gross negligence, we compensate the full damage and the limits below do not apply.
3. Only where the damage is caused by our ordinary negligence (negligence that is neither intentional nor gross), our liability is limited to ordinary and direct damage you actually suffered, up to the greater of (a) the total you paid us for the Service in the 12 months before the event that caused the damage and (b) JPY 10,000.
4. If you are a consumer under the Consumer Contract Act of Japan, the limit in paragraph 3 likewise applies only to our ordinary negligence and does not release us from liability for intent or gross negligence.
5. If you are a business, we are not liable for lost profits, indirect damage or special damage caused by our ordinary negligence.

## Article 15 (Your responsibility) {#indemnification}

If a dispute with a third party arises because you breached these Terms or for a reason attributable to you, you will resolve it at your own responsibility and cost, and compensate us for any resulting damage, including reasonable attorneys' fees.

## Article 16 (Exclusion of anti-social forces) {#anti-social-forces}

1. You and we each represent and guarantee, now and in the future, that we are not an organised crime group, a member of one, a company related to one, a corporate racketeer or similar ("anti-social forces"), and have no relationship with anti-social forces.
2. If either party breaches this, the other party may terminate the Agreement without notice.

## Article 17 (Assignment) {#assignment}

1. You may not assign your position or rights and obligations under the Agreement to a third party without our written consent.
2. If we transfer the business of the Service to a third party, we may transfer our position, rights and obligations under the Agreement and your information to the transferee in accordance with the law. We will tell you in advance.

## Article 18 (Severability) {#severability}

If any provision of these Terms, or part of one, is held invalid or unenforceable under the Consumer Contract Act or any other law, the rest of these Terms remains in effect.

## Article 19 (Governing law) {#governing-law}

These Terms and the Agreement are governed by and construed in accordance with the laws of Japan (日本法).

## Article 20 (Jurisdiction) {#dispute-resolution}

The Shizuoka District Court (静岡地方裁判所) in Japan has exclusive jurisdiction in the first instance over any dispute between you and us concerning the Service. This does not restrict any right concerning jurisdiction that the law gives you as a consumer.

## Article 21 (Contact) {#contact-us}

For questions about these Terms or the Service, contact:

- {{ company_name }} (SciTeX Inc.)
- Address: {{ company_address }}
- Email: {{ contact_email }}

## Article 22 (Governing language) {#governing-language}

These Terms are made in English and Japanese. The English version is the governing version; the Japanese version is a translation provided for reference. If the two versions differ or conflict, the English version prevails.

Supplementary provision: these Terms apply from {{ effective_en }}.
