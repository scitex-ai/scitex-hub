# Stripe test-mode setup + demo script

> **Current model (operator decision 2026-12-15).** Free (no card) + two monthly
> plans, **Academic** and **General** (card required, first month free, cancel
> anytime, included usage credit each month, metered overage up to a user cap)
> + prepaid **credit packs**. Every number comes from the pricing SSOT:
> `apps/infra/public_app/data/pricing.json` (plan rows: price, trial days,
> included credit, storage, cap default/max) and `CREDITS` / `CLOUD_PLAN` in
> `config/settings/settings_commerce.py` (packs, free grant). Nothing here or in
> a template restates them.
>
> **Live payments stay OFF.** `SCITEX_HUB_SUBSCRIPTIONS_ENABLED=1` opens the
> monthly plans and `SCITEX_HUB_CREDITS_PURCHASES_ENABLED=1` opens the packs,
> and BOTH also require a Stripe **test** key (`sk_test_`/`rk_test_`): with a
> live key every paid control is hidden and every paid POST charges nothing.
> A live switch is a separate, reviewed change after Stripe approval.

## The one Billing page (`/accounts/settings/billing/`)

| Card | What it shows | Code |
|---|---|---|
| Plan | current plan; **Upgrade to SciTeX Cloud Pro Academic / Pro General** (Free accounts; Academic needs an eligible, verified email — the eligibility check sits below the buttons); first-month-free end date; "Renews on" or "Ends on … it will not renew"; monthly cap and its maximum; **Cancel plan**; **Card and invoices (Stripe)** (Customer Portal) | `spend_app/credits/views.py` `_plan_context`, template `spend_app/credits_billing.html` |
| Credit balance | free/plan credit left + purchased credit | `credits/ledger.py` |
| Add credit | the packs (`CREDITS["packs"]`) | `credits/purchase.py` |
| Receipts | pack receipts + plan invoices (Stripe-hosted links) | `purchase.receipts`, `plan_checkout.invoices` |

## Monthly plan lifecycle

| Step | Stripe | Hub |
|---|---|---|
| Upgrade | Checkout `mode=subscription`, `payment_method_collection=always`, `trial_period_days` = the row's `free_trial.days`, metadata `{user_pk, pricing_id}` | `POST /billing/subscribe/checkout/` → `public_app/services/plan_checkout.py` |
| Subscription created / updated / deleted | `customer.subscription.*` | mirrored into `PlanSubscription` (`stripe_provider._sync_subscription`); `deleted` → back to Free |
| Each period paid (the $0 first-month invoice too) | `invoice.paid` / `invoice.payment_succeeded` | `spend_app/credits/plan_grants.grant_for_invoice`: unused included credit expires, the row's `included_compute_credit` is granted; key `plan-grant:<invoice>` |
| Cancel | `Subscription.modify(cancel_at_period_end=True)` (Billing or Portal) | "Ends on …" until the period ends, then `deleted` |
| Period ends (renewal invoice opened as a draft) | `invoice.created` (`billing_reason` ≠ `subscription_create`) | `spend_app/credits/overage_billing.py`: the period's metered overage (usage the balance could not cover, `ledger.overage_usd`) capped at the holder's monthly cap (`gate.effective_cap`) is added to that draft as ONE invoice item; row `OverageCharge`, key `invoice:<renewal invoice>` |
| Renewal already finalized / plan ended | `invoice.paid` of a renewal with no overage line yet; `customer.subscription.deleted` | the same period is charged on its own invoice (`metadata.kind=plan_overage`), finalized and paid at once; key `final:<subscription>` for the last period |
| Payment failed | `invoice.payment_failed` | `spend_app/services/dunning.py`: past due → grace → read-only, never deletes; the overage line is marked failed and usage beyond the included credit is paused (`api_admission`, 402 `host.payment_past_due`) until paid |
| Return from Checkout | `?subscribe=complete&session_id=…` | read back from Stripe (`plan_checkout.complete_from_return`): a backup for hosts that cannot receive webhooks |

Overage: windows are contiguous per account (each starts where the previous
one ended), the charge is `min(overage, cap)` rounded down to the cent (CHECK
constraints on `OverageCharge`), and the Stripe idempotency key is the period
key, so a period is charged once. With a live key the period is recorded as
`held` and nothing is sent. The Billing page shows "this period so far" and
each period's line with its invoice; the Stripe receipt carries the same line.

Idempotency: each webhook event is claimed once by its event id
(`public_app/services/webhook_processing.py`), and every ledger write has its own
key (`plan-grant:<invoice>`, `purchase:<checkout session>`), so a retry, the
two invoice events and the browser read-back credit once. While a plan is
current, the calendar-month free grant is not added.

Goal: the paid journey (sign up, add card, trial, choose plan, cancel) works in
Stripe TEST mode the moment keys are added. No real money moves in test mode.

Code map:

| Piece | Where |
|---|---|
| Provider interface (views only use this) | `apps/infra/public_app/services/billing_provider.py` |
| Stripe implementation | `apps/infra/public_app/services/stripe_provider.py` |
| Card setup (Checkout, `mode="setup"`) | `apps/infra/public_app/services/stripe_setup.py` |
| Endpoints | `apps/infra/public_app/views/billing.py`, `urls/pages.py` |
| Billing page | `/accounts/settings/billing/` (`accounts_app/views/billing_views.py`) |
| Catalog bootstrap | `python manage.py stripe_bootstrap_test` |
| Prices (SSOT, USD, tax included) | `apps/infra/public_app/data/pricing.json` |

## 1. Environment variables

| Variable | Required | Value |
|---|---|---|
| `SCITEX_HUB_STRIPE_SECRET_KEY` | yes | `sk_test_...` (Dashboard > Developers > API keys, **Test mode** toggle on) |
| `SCITEX_HUB_STRIPE_WEBHOOK_SECRET` | yes | `whsec_...` from `stripe listen` (dev, section 4) or the Dashboard endpoint (public hosts) |
| `SCITEX_HUB_STRIPE_PRICE_SUBSCRIPTION_STUDENT` | for plan selection | `price_...` printed by the bootstrap command |
| `SCITEX_HUB_STRIPE_PRICE_SUBSCRIPTION_GENERAL` | for plan selection | `price_...` printed by the bootstrap command |
| `SCITEX_HUB_BILLING_PROVIDER` | no | `stripe` (default) |

No publishable key (`pk_test_...`) is needed: card entry happens on
Stripe-hosted pages (Checkout and the Customer Portal), reached by server-side
redirects, so no Stripe.js runs on our pages.

Put the values in `SECRET/.env.dev` (never commit them), then recreate the
Django container so settings reload.

Without keys, nothing breaks: signup works and lands on the profile page, and
the billing page says "Card registration opens soon".

## 2. Get test keys

1. Sign in at <https://dashboard.stripe.com>, switch **Test mode** on (top right).
2. Developers > API keys > reveal the **Secret key** (`sk_test_...`).
   A restricted key (`rk_test_...`) also works if it has write access to
   Customers, Checkout Sessions, SetupIntents, Payment Methods, Products,
   Prices, Subscriptions and Billing Portal Sessions.

## 3. Create products and prices

```bash
docker exec -it scitex-hub-dev-django-1 python manage.py stripe_bootstrap_test
```

It reads the subscription rows of `pricing.json` (SciTeX Cloud Pro Academic $19/mo, SciTeX
Cloud Pro General $39/mo; names from `settings.CLOUD_PLAN`), creates or finds them in Stripe (product id
`scitex-<pricing id>`, renamed when CLOUD_PLAN renames the plan, price `lookup_key` includes the amount, `tax_behavior`
inclusive) and prints only the `SCITEX_HUB_STRIPE_PRICE_*=price_...` lines.
Re-running creates nothing new. It refuses a live key unless given `--live`.

Currency: every price is created with `currency="usd"` explicitly, so it works
on the "SciTeX Inc. sandbox" account whose default currency is JPY. Stripe
charges the card in USD and settles to the JPY balance with conversion (Stripe
shows the conversion fee in the balance transaction). Customers are billed in
USD, matching `/tokushoho/`.

## 4. Webhook

Endpoint path: `/billing/webhook/stripe/`

Events to send:

- `checkout.session.completed` (marks the card usable; required)
- `customer.subscription.created`, `customer.subscription.updated`, `customer.subscription.deleted` (mirror plan status; required)
- `invoice.created` (adds the period's overage to the renewal draft; required for metered plans)
- `setup_intent.succeeded`, `invoice.paid`, `invoice.payment_failed` (recorded in `BillingEvent` for audit; plan status follows from the subscription events)
- `charge.refunded` (removes refunded credit-pack credit; required once packs are sold)
- `charge.dispute.created`, `charge.dispute.closed` (hold and, if won, release a disputed pack's credit; required once packs are sold)

The endpoint needs no login and no CSRF token (it is `csrf_exempt`; the
signature is its only authentication), and no middleware redirects it.

### Dev (behind Cloudflare Access): Stripe CLI forwarding — the method in use

Verified 2026-12-16 on compute-03. Stripe's servers cannot reach
`https://compute-03-net.scitex.ai/billing/webhook/stripe/` (Cloudflare Access
answers 302); the Access bypass for that one path is requested in
`GITIGNORED/HANDOFF_affairs-a5.md`. Until then dev receives events through the
Stripe CLI, which opens an OUTBOUND connection to Stripe:

```bash
# on compute-03; the CLI is ~/.local/stripe-cli/stripe (sha256-checked release tarball)
KEY=$(docker exec scitex-hub-dev-django-1 printenv SCITEX_HUB_STRIPE_SECRET_KEY)   # sk_test_ only
STRIPE_API_KEY=$KEY ~/.local/stripe-cli/stripe listen --print-secret   # whsec_ for SCITEX_HUB_STRIPE_WEBHOOK_SECRET
EVENTS=checkout.session.completed,customer.subscription.created,customer.subscription.updated,customer.subscription.deleted,invoice.paid,invoice.payment_succeeded,invoice.payment_failed,charge.refunded,charge.dispute.created,charge.dispute.closed,setup_intent.succeeded
STRIPE_API_KEY=$KEY setsid nohup ~/.local/stripe-cli/stripe listen --events $EVENTS \
  --forward-to http://127.0.0.1:8000/billing/webhook/stripe/ \
  --headers "Host: compute-03-net.scitex.ai,X-Forwarded-Proto: https" \
  > /scratch/ywatanabe/stripe-listen-dev.log 2>&1 < /dev/null &
```

Stripe CLI 1.56 refuses to start without `--events` ("must specify events to
forward"); it then prints `Ready!` in its log. The `whsec_` goes in the dev billing overlay (`dev-django-overlays/billing-test.compose.json`,
with the two flags), applied with `dev_django_overlays.py apply`. To replay one
event without the CLI, sign it with that secret exactly as Stripe does
(`t=<ts>,v1=HMAC-SHA256("<ts>." + body)`) and POST it; the tests do this
(`tests/apps/spend_app/_credits_http.signed_webhook`, lifecycle step B08).

### Dev, earlier notes

Stripe cannot reach a URL behind Cloudflare Access, so dev receives events
through `stripe listen`, which opens an outbound connection to Stripe and
replays events locally. It is meant to run as a `scitex-hub-dev-stripe-listen`
sidecar that shares the Django container's network namespace. As of 2026-11-29
no such sidecar exists in the dev compose and the Stripe CLI is not installed on
compute-03, so dev relies on the return read-back described above:

```bash
stripe listen \
  --forward-to http://127.0.0.1:8000/billing/webhook/stripe/ \
  --headers "Host: compute-03-net.scitex.ai"
```

- `--headers Host:` makes the forwarded request pass `ALLOWED_HOSTS`.
- The CLI authenticates with the test secret key (`--api-key sk_test_...` or
  `STRIPE_API_KEY` env); `stripe listen --print-secret` prints the `whsec_...`
  to put in `SCITEX_HUB_STRIPE_WEBHOOK_SECRET`. It normally survives sidecar
  restarts; if deliveries start returning 400 `invalid_signature`, print it
  again and update the env.
- Name the events with `--events` (above); CLI 1.56+ no longer forwards everything by default.
- Run it on compute-03 directly the same way if the sidecar is not running;
  point `--forward-to` at the Django port published on that host.
- Watch deliveries in the sidecar log: `docker logs -f scitex-hub-dev-stripe-listen`
  (each line shows the event type and our HTTP status; 200 is success).

### Prod or any publicly reachable host: Dashboard endpoint

Dashboard > Developers > Webhooks > Add endpoint >
`https://<host>/billing/webhook/stripe/`, select the events above, then copy
the endpoint's signing secret. Make sure no Access policy or WAF challenge sits
in front of `POST /billing/webhook/stripe/`.

## 5. Customer Portal (change card, change plan, invoices)

Test mode: Settings > Billing > Customer portal > **Save** once (the portal
needs a saved configuration). Enable: update payment method, cancel at period
end, switch plans (add both SciTeX Cloud products), invoice history.

## 6. Test cards

| Card | Behaviour |
|---|---|
| `4242 4242 4242 4242` | succeeds, no authentication |
| `4000 0025 0000 3155` | requires 3D Secure at setup; later off-session charges succeed |
| `4000 0000 0000 9995` | declined (insufficient funds), to show the failure path |

Any future expiry, any 3-digit CVC, any postal code.

## 7. Demo script (click path)

1. Open `https://compute-03-net.scitex.ai/auth/signup/`. Point at the copy:
   "card required, no charge during the trial". Sign up with a fresh email and enter the emailed code.
2. You land on **Settings > Billing** with the welcome banner, and the Trial
   card shows the trial end date (registration + 30 days).
3. Click **Add card**. Stripe Checkout opens (setup mode, no amount). Enter
   `4000 0025 0000 3155`, complete the 3D Secure test page.
4. Back on Billing, the card shows `visa •••• 3155  Verified` (refresh once if
   the webhook is a second behind).
5. In **Plan**, click **Upgrade to SciTeX Cloud Pro General — $39.00 per month**. The plan shows
   `active` with a renewal date; in the Stripe Dashboard the subscription
   starts at the registration date (backdated, per the 特商法 page) and the
   first invoice is paid.
6. Click **Open billing portal** to show invoices and card change, then return.
7. Click **Cancel plan**. The plan shows "Ends on …; it will not renew"
   (cancel at period end, no proration, matching 特商法).
8. Optional: in the Dashboard, cancel the subscription immediately; the
   `customer.subscription.deleted` webhook flips the plan off on refresh.

## 8. Known gaps (not in this change)

- Card data retention after an unconverted trial (特商法: discard after 7 days)
  is not automated; detach payment methods manually for now.
- "One trial per email or card" is not enforced (needs card fingerprint check).
- No automatic Japanese consumption-tax breakdown on invoices: Stripe Tax is
  not enabled and the 適格請求書 registration number is not on invoices.
- The legacy staff-only `billing/checkout/` uses `SCITEX_HUB_BILLING_PLANS`
  (JPY); do not set that variable, it would replace the USD table on /tokushoho/.
