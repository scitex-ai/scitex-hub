# Privacy Policy

Last updated: {{ updated_en }}

{{ company_name }} (SciTeX Inc., "we", "us") handles personal information in SciTeX Cloud, including the scitex.ai website, API, CLI, MCP, SDK and related services (the "Service"), as described in this Policy and in accordance with the Act on the Protection of Personal Information of Japan (the "APPI") and other laws. This English version of this Policy is the governing version; the Japanese version is a translation for reference (section 15).

## 1. Who we are {#controller}

- Name: {{ company_name }} (SciTeX Inc.)
- Representative: {{ company_representative }}
- Address: {{ company_address }}
- Contact for personal information: {{ contact_email }}

## 2. Information we collect {#information-collected}

| Category | Main items | How we obtain it |
|---|---|---|
| Account information | Email address, name, username, affiliation, password (stored hashed; we cannot see the original), and the institutional email address used to confirm eligibility for the academic plan | You enter it |
| Sign-in with external services | Email address (from ORCID only if you made it public), name and account ID provided by Google or ORCID when you sign in with them | From that provider, at your request |
| Payment information | Stripe customer ID, card brand, last four digits and expiry date, billing country, and transaction history (we do not hold card numbers) | From Stripe |
| Usage records | IP address, browser and device information, access times, sign-in history, API call records (API key ID, operation, count), and compute, storage and network usage | Collected automatically |
| User Content | Research data, code, manuscripts and other content you upload or create | You upload it |
| Enquiries | Name, email address and the content of your enquiry | You enter it |

If your User Content contains other people's personal information, you are responsible for obtaining any consent and completing any procedure needed to collect and use it. We handle User Content only as needed to provide the Service.

## 3. Purposes of use {#purposes}

We use personal information to:

1. provide the Service, verify identity and manage accounts;
2. bill and collect payments and prevent fraudulent payments;
3. measure usage, manage Usage Limits and free allowances, and prevent free allowances from being obtained improperly through multiple accounts;
4. keep the Service secure and respond to unauthorised access, attacks and breaches of the Terms of Use;
5. respond to enquiries and provide support;
6. send important notices about changes to the Terms of Use, prices, outages and security;
7. analyse use statistically, in a form that does not identify individuals, to improve the Service and develop new features;
8. tell you about new features and events (you can unsubscribe at any time); and
9. comply with the law.

If we change a purpose, we will do so only within a scope reasonably related to the previous purpose and will publish the new purpose on the Service.

## 4. Provision to third parties {#third-party-provision}

We do not provide personal data to third parties without your prior consent, except:

1. in the cases listed in Article 27(1) of the APPI (for example, where required by law, or where necessary to protect a person's life, body or property);
2. when we entrust the handling of personal data to a processor to the extent needed for the purposes of use (section 5); and
3. when it is provided as part of a business succession, such as a merger.

Profiles and projects you set to public are published according to that setting.

## 5. Processors {#processors}

We entrust the handling of personal data to the following processors. We select processors carefully and supervise them through contracts and other appropriate means.

| Processor | Service performed | Main personal data | Country |
|---|---|---|---|
| Stripe (Stripe, Inc. and its affiliates) | Card payment processing and fraud prevention | Email address, name, card details (you enter them directly on Stripe's page), amount charged, transaction information | United States |
| Cloudflare, Inc. | Network delivery (CDN and DNS) and protection against attacks | IP address, access information, content of the traffic it relays | United States |
| GMO Internet Group, Inc. (Onamae.com) | Sending and receiving email | Email address, content of emails | Japan |
| AI model providers (only when you use AI features) | Processing for AI features | The content you pass to the AI feature | Depends on the provider (section 6) |

For web analytics we use Umami, which we run on our own server. Umami uses no cookies, and the events we send contain no name, email address, IP address or other personal information. Sending events to Umami is therefore not a provision of personal data.

The Service's data is stored on servers in Japan that we manage.

## 6. Transfers to third parties in foreign countries {#cross-border}

Some of the processors in section 5 are in the United States. Under their contracts with us, these processors maintain a system for continuously taking measures in line with the purpose of Chapter 4, Section 2 of the APPI (a system meeting the standards set under Article 28(1) of the APPI).

- **Country**: United States of America
- **Its system for protecting personal information**: The United States has no comprehensive federal law equivalent to the APPI; personal information is protected by sector-specific federal laws and by state laws such as the California Consumer Privacy Act. For details, see the survey of foreign personal information protection systems published by Japan's Personal Information Protection Commission.
- **Measures taken by the processors**: under their contracts with us (including data processing agreements), they handle personal data only within the scope of the entrusted work, take security measures, manage their sub-processors, and notify us of any breach.

As required by Article 28(3) of the APPI, at least once a year we check, through the contracts and public information, how the processors carry out these measures and whether any foreign system could affect them. On request, we will tell you how this system is maintained and summarise the measures.

{% if free_ai %}Free messages are sent to {{ free_ai.name }} ({{ free_ai.country_en }}). {% endif %}On request to the contact in section 14, we will tell you the name and country of the AI model provider used by an AI feature. Sending content to a provider for which you configured your own API key is done on your own instruction. We do not use your data to train AI. For an AI you use with your own key, that company's terms apply.

We use a web search service (Brave Search), which receives the words of a search when you let the AI search the web. We show you the words of a web search and ask before they are sent, unless every file of your project is marked public. We do not store the search results.

## 7. Security measures {#security}

To prevent leakage, loss or damage of personal data, we take the following measures:

1. **Basic policy**: we have set and published this Policy.
2. **Handling rules**: we have set how personal data is handled, and who is responsible, at each stage: collection, use, storage, provision and deletion.
3. **Organisational measures**: our representative is responsible for the handling of personal data, and we have set procedures for reporting and responding to incidents such as leaks.
4. **Personnel measures**: anyone who handles personal data is bound by confidentiality and is trained in its handling.
5. **Physical measures**: we control entry to areas where servers are installed and take measures against theft and loss of equipment and electronic media.
6. **Technical measures**: role-based access control, encryption in transit (TLS), password hashing, monitoring for unauthorised access, and data backups.
7. **Understanding the external environment**: where personal data is handled abroad, we take measures based on our understanding of that country's system, as described in section 6.

If a leak or similar incident occurs that may harm individuals' rights and interests, we will report it to the Personal Information Protection Commission and notify the individuals concerned as required by law.

## 8. Retention {#retention}

| Information | Retention period |
|---|---|
| Account information and User Content | While the account exists. Deleted within 30 days after the account is deleted (within 90 days from backups) |
| Payment and transaction records | 7 years, as required by law (such as the Corporation Tax Act) |
| Access logs, sign-in history and API call records | 1 year as a rule (records under investigation for misuse are kept until the investigation ends) |
| Enquiry records | 3 years after the enquiry is resolved |

However, for an AI that is shown on screen as recording its use, we keep the records of input, output and the approval of that use for one year from each use, including after the account is deleted, and then delete them (deletion from backups takes some further days).

## 9. Requests for disclosure, correction and deletion {#requests}

You may ask us to notify you of the purposes of use of, disclose (including records of provision to third parties), correct, add to or delete, stop using or erase, or stop providing to third parties, the retained personal data we hold about you (Articles 32 to 35 of the APPI). You can view, correct and delete much of it yourself in your account settings.

How to make a request:

1. **Where**: email {{ contact_email }} from your registered email address, with the subject "Personal information request".
2. **Identity check**: we confirm your identity by the registered email address and may ask for further confirmation if needed. A request made through an agent must include a power of attorney and the agent's proof of identity.
3. **Response**: as a rule by email (electronic records), without delay.
4. **Fee**: none.
5. **If we cannot comply**: where the law allows us to refuse, we will tell you so and why.

## 10. Cookies and analytics {#cookies}

1. We use only the cookies needed to keep you signed in, protect against forged requests (CSRF) and remember your language. We use no advertising or tracking cookies.
2. For analytics we use Umami, run by us and without cookies, as described in section 5. We use only aggregated statistics and do not identify individuals.

## 11. Users outside Japan {#international}

If you live in the European Economic Area or the United Kingdom, the EU General Data Protection Regulation or the UK GDPR may apply. We process personal data on the basis of performing our contract with you (providing the Service and taking payment), complying with legal obligations, our legitimate interests (security, fraud prevention and improving the Service), and your consent (optional announcements). You have the rights of access, rectification, erasure, restriction of processing, data portability and objection, and you may complain to the supervisory authority in your country. Requests are handled through the contact in section 9.

## 12. Minors {#children}

Minors must have the consent of a parent or legal guardian to use the Service.

## 13. Changes to this Policy {#changes}

We may change this Policy when laws or the Service change. We will announce important changes on the Service and by email to your registered address.

## 14. Contact {#contact}

- {{ company_name }} (SciTeX Inc.), personal information enquiries
- Address: {{ company_address }}
- Email: {{ contact_email }}

We are not a member of an accredited personal information protection organisation.

## 15. Governing language {#governing-language}

This Policy is made in English and Japanese. The English version is the governing version; the Japanese version is a translation provided for reference. If the two versions differ or conflict, the English version prevails.

Supplementary provision: this Policy applies from {{ effective_en }}.
