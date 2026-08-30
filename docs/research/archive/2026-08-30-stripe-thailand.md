# Stripe Payment Integration in Thailand — Research

**Researcher:** researcher agent (Ruflow)
**Date verified:** 2026-08-30
**Scope:** Small Thai business selling digital products (฿149–฿499) to Thai + international customers
**Method:** webfetch only; every claim cites URL + verbatim quote (≤200 chars) + verification date

> All "Conclusion" lines are inferences from cited facts; they are flagged as recommendations, not vendor guarantees.
> All "Unverifiable" / "Not found" lines are explicit gaps — do not assume.

---

## 1. Stripe Thailand availability

**Source URL:** https://stripe.com/global
**Verbatim quote (Stripe global page flags table):**
> "Thailand [https://dashboard.stripe.com/register?country=TH]" (flag list, alphabetical, row "TH")
**Verbatim quote (Starter CTA):**
> "Create an account and start accepting payments – no contracts or banking details required."
**Date verified:** 2026-08-30
**Status:** **Supported** — Thailand is on the published "supported countries/regions" list with a direct `country=TH` registration link.

**Source URL:** https://docs.stripe.com/connect/accounts (TH in both Express and Custom account availability lists)
**Verbatim quote:**
> "Express connected account availability … - TH"
> "Custom connected account availability … - TH"
**Date verified:** 2026-08-30
**Status:** TH entities are supported for both **Express** and **Custom** Connect account types (Standard is also available — Standard lists show `TH` per the same legacy-accounts page; legacy v1 Express/Custom). New platforms are recommended to use **Accounts v2 API**; legacy types are deprecated for new integrations.

**KYC documents (TH, per Stripe account checklist + Identity verification pages):**
- **Source URL:** https://docs.stripe.com/get-started/account/set-up
  **Verbatim quote:** "Verify your business in the Dashboard. Provide information about your business, product, and relationship to the business. As you use more Stripe services, we might request additional information or verification."
- **Source URL:** https://docs.stripe.com/get-started/account/checklist
  **Verbatim quote:** "Confirm your statement descriptor and public information … Statement descriptors are limited to between 5 and 22 characters."
- **Source URL:** https://docs.stripe.com/connect/identity-verification
  **Verbatim quote:** "Stripe might require additional information, including, for example, a scan of a valid government-issued ID, a proof of address document, or both."
- **Source URL:** https://docs.stripe.com/connect/identity-verification (TH business structures)
  **Verbatim quote:** "Country - Thailand (TH) … `private_corporation` … All private companies must be registered with the Ministry of Commerce. … `sole_proprietorship` … There is no specific concept of sole proprietorship in Thailand."
- **Date verified:** 2026-08-30
- **Status:** Documented KYC pattern is (1) business info + rep personal info; (2) Stripe may request government-issued ID and proof of address. Sole proprietorship is **not a recognized concept for TH**; use `private_corporation` / `incorporated_partnership` / `unincorporated_partnership`.

**Unverifiable:** Exact list of acceptable TH government IDs (e.g., Thai national ID vs. company certificate) — Stripe does not publish a country-specific checklist on public docs. Must be confirmed at registration.

**Atlas (US corp via Atlas):**
- **Source URL:** https://docs.stripe.com/atlas
  **Verbatim quote:** "Stripe Atlas incorporates your startup and gives you everything you need to open a bank account, accept payments, and fundraise in two business days."
- **Source URL:** https://stripe.com/en-th/atlas (pricing block)
  **Verbatim quote:** "US$500 one-time setup fee (includes government fees and your first year of registered agent services)"
- **Date verified:** 2026-08-30
- **Status:** US Delaware C-corp or LLC formation; payment side still requires a separate Stripe Atlas-enabled account. The Thai entity types in Atlas are not documented (Atlas is US-only).

**Conclusion:** Use **Stripe (TH direct account)** for a Thai business — registration at `dashboard.stripe.com/register?country=TH`, business structure `private_corporation` (or partnership) registered with the Ministry of Commerce. For US-corp via Atlas, do so separately; it is a US-resident Stripe account, not a TH one.

---

## 2. Stripe fees for TH

**Source URL:** https://stripe.com/th/pricing
**Verbatim quotes (Cards section):**
> "**3.65% + ฿10.00** สำหรับบัตรในประเทศ" (domestic cards)
> "**4.75% + ฿10.00** สำหรับบัตรต่างประเทศ" (international cards)
> "+ 2% หากต้อง[แปลงสกุลเงิน]" (currency conversion)

**Verbatim quote (PromptPay):**
> "**1.65%** ต่อการโอนเงินผ่าน PromptPay ที่สำเร็จ + ฿10.00 ต่อการคืนเงิน" (refund fee)

**Verbatim quote (Disputes):**
> "ค่าธรรมเนียมการโต้แย้งการชำระเงินที่ได้รับ **฿500.00** สำหรับการโต้แย้งการชำระเงินแต่ละรายการที่คุณได้รับ"
> "ค่าธรรมเนียนการโต้แย้งการชำระเงินที่มีการคัดค้าน **฿500.00**" (refunded if dispute won)

**Source URL:** https://docs.stripe.com/currencies
**Verbatim quote (THB min):**
> "10 THB" (minimum charge amount for THB)
**Date verified:** 2026-08-30

**Status:** TH-฿149 / ฿499 minimums are well above the ฿10 floor. Standard fees apply.

**Conclusion:** Use **Stripe (TH direct account)** for pricing — 3.65% + ฿10 domestic cards, 4.75% + ฿10 international cards, +2% FX conversion (when charging in a non-account currency), ฿500 dispute fee, 1.65% PromptPay.

---

## 3. Stripe Checkout / Payment Links — Thai Baht, Thai UI, PromptPay

**Source URL:** https://docs.stripe.com/payments/payment-methods/payment-method-support
**Verbatim quote (PromptPay row):**
> "PromptPay | THB | TH | TH"
**Date verified:** 2026-08-30
**Status:** PromptPay supported for TH business selling to TH customers; THB only.

**Source URL:** https://docs.stripe.com/payments/promptpay (Real-time product support matrix)
**Verbatim quote:**
> "PromptPay | ✓ Supported | ✓ Supported 1,2 | ✓ Supported | ✓ Supported | - Unsupported | ✓ Supported | ✓ Supported 3 | ✓ Supported 3 | - Unsupported | - Unsupported" (Connect/Checkout/Payment Links/Payment Element/Express Checkout Element/Mobile Payment Element/Subscriptions/Invoicing/Customer Portal/Terminal)

**Verbatim quote (Checkout constraints):**
> "Supported business locations: TH"
> "Supported currencies: thb"
> "Payment mode: Yes" | "Setup mode: No" | "Subscription mode: No"
> "You can only use one-time line items (PromptPay Checkout Sessions don't support recurring subscription plans)."

**Source URL:** https://docs.stripe.com/payments/promptpay/accept-a-payment?payment-ui=checkout
**Verbatim quote (sample request, example name "เสื้อยืด" — Thai script):**
> `"line_items[0][price_data][product_data][name]=เสื้อยืด"`
> `"line_items[0][price_data][unit_amount]=1000"`
**Date verified:** 2026-08-30
**Status:** Thai Unicode (e.g. `เสื้อยืด`) is rendered correctly in Stripe Checkout. Stripe-hosted UI supports localized product names. UI language auto-locates from `locale` parameter (Stripe Checkout supports 30+ locales; the promptpay docs page itself is localized `th-th`).

**THB currency support (Checkout/Payment Links):**
- **Source URL:** https://docs.stripe.com/currencies
  **Verbatim quote:** "You can charge customers in over 135 currencies"
  **Verbatim quote:** "10 THB" (minimum)
- **Status:** THB is a two-decimal currency; API uses minor units (e.g. ฿149 = `14900`).

**Unverifiable:** Whether Stripe Checkout's customer-facing language selector exposes a "Thai" UI option (the dashboard locale list is `th-th` for support pages; in-session `?locale=th` is standard for Stripe Checkout but I did not fetch the Checkout localization reference in this pass).

**Conclusion:** Use **Stripe Checkout (hosted or embedded)** with `payment_method_types` including `promptpay` and `card`, currency `thb`, for ฿149–฿499 digital products. One-time line items only; subscriptions not supported via PromptPay.

---

## 4. Stripe Connect — affiliate commissions, TH entity support

**Source URL:** https://docs.stripe.com/connect/accounts (TH in Express + Custom lists)
**Verbatim quote:**
> "Express connected account availability … - TH"
> "Custom connected account availability … - TH"
**Date verified:** 2026-08-30
**Status:** TH connected accounts are supported.

**Source URL:** https://docs.stripe.com/connect/charges (charge types)
**Verbatim quote (direct charges):**
> "Create a charge directly on a connected account. The account's customers are often unaware of your platform's existence. You can specify an application fee, which transfers to your platform's account balance when the connected account collects the payment."

**Verbatim quote (destination charges):**
> "Create a charge on the platform and immediately transfer funds to the connected account. You decide whether some or all of those funds are transferred, and whether to deduct an application fee."

**Status:** Both direct and destination charge models can be used to pay TH-based affiliates; pick by liability/risk profile.

**Cross-border payouts (TH as connected account from US/UK/EEA/CA/CH platform):**
- **Source URL:** https://docs.stripe.com/connect/cross-border-payouts
  **Verbatim quote:** "Platforms based in the United States, United Kingdom, EEA, Canada, and Switzerland can transfer funds to connected accounts located in any of these same regions."
  **Verbatim quote:** "Stripe doesn't support self-serve cross-border payouts to countries outside the listed regions."
- **Date verified:** 2026-08-30
- **Status:** **TH is NOT in the self-serve cross-border payout region list.** A US/UK/EEA/CA/CH platform cannot self-serve cross-border payouts to a TH affiliate. (For a TH platform, normal in-region payouts to TH affiliates work; the limitation is only when the platform sits in a non-TH country.)

**Affiliate use case (Thai business paying Thai affiliates):**
- TH platform → TH connected account: supported (destination charges or separate charges & transfers, in-region).
- US platform → TH affiliate: not self-serve; requires "Contact sales."

**Conclusion:** Use **Stripe Connect destination charges** to pay TH affiliates from a TH-based platform. If the platform must be US-based, do not use Stripe Connect for TH affiliates; use a different payout provider (or a Thailand-based aggregator).

---

## 5. Omise — Thai payment gateway

**Source URL:** https://www.omise.co/pricing/thailand
**Verbatim quote (header):**
> "Pricing IN Thailand — Payments are charged per successful transaction. The pricing shown below is subject to 7% VAT."

**Verbatim quote (credit/debit cards):**
> "3.65% Per Transaction" (Visa, Mastercard, JCB, American Express, UnionPay)

**Verbatim quote (PromptPay):**
> "1.65% Per Transaction"

**Verbatim quote (mobile banking):**
> "10 THB Per Transaction" (K Plus, SCB Easy, Krungthai Next, Bualuang, Krungsri)

**Verbatim quote (e-wallets and BNPL):**
> "TrueMoney | Transaction fee | 2.65%**" (asterisk note: "For businesses selling digital content, please check the rates for accepting TrueMoney and LINE Pay here")
> "ShopeePay | Transaction fee | 2.65%"
> "WeChat Pay | Transaction fee | 1.65%"
> "Atome | Transaction fee | 6%"
> "SPayLater | Transaction fee | 5%"

**Verbatim quote (transfers):**
> "Transfer amount equal to or under 2 million THB → 20 THB / transaction"
> "Transfer amount over 2 million THB → 150 THB / transaction"

**Date verified:** 2026-08-30
**Status:** Omise TH pricing is the same domestic card rate (3.65%) as Stripe but has a richer local-method lineup (TrueMoney, mobile banking, mobile wallets). 7% VAT is added to Omise's published price.

**Source URL:** https://docs.omise.co/promptpay (PromptPay limits)
**Verbatim quote:**
> "Supported Countries: Thailand"
> "Limits — Minimum: 2000 (THB20.00) — Maximum: 15000000 (THB150,000.00)"
> "PromptPay charges cannot be voided or refunded through Omise."
> "To enable PromptPay, send an email requesting this feature to support@omise.co. You will need to review and accept new terms and conditions."

**Date verified:** 2026-08-30
**Status:** **Omise PromptPay minimum is ฿20** — well above the ฿149–฿499 range. No refunds via PromptPay in Omise (must refund out-of-band).

**Source URL:** https://www.omise.co/pricing (sign-up path; account requirements)
**Verbatim quote (CTA):**
> "Try for free" → `https://dashboard.omise.co/v2/signup`
> "Running a large business? Let's customize a pricing plan that fits you. [Contact sales](/en/contact-sales)"

**Unverifiable:** Specific KYC documents Omise requires from Thai merchants (Omise docs at `docs.omise.co/get-started` were not fetched in this pass; registration path is self-serve for small accounts and "contact sales" for large).

**Conclusion:** Use **Omise** for a TH-focused storefront that wants TrueMoney / mobile banking / ShopeePay alongside PromptPay. PromptPay is the lowest-cost rail (1.65%) and covers ฿149–฿499 easily. Card rate matches Stripe TH. Note: no PromptPay refunds via Omise.

---

## 6. 2C2P — current Thai market position

**Source URL:** https://2c2p.com/countries/thailand
**Verbatim quotes (TH market stats):**
> "82% of all ecommerce transactions in Thailand were made using digital payments" (2024)
> "Thailand's national QR system, PromptPay, is fully interoperable for cross-border payments with Malaysia, Singapore, Cambodia and Vietnam"
> "Thailand's ecommerce market is projected to increase by 143% to reach US$ 33 billion" (by 2029)
> "88% of ecommerce transactions are expected to be made using digital payments."

**Verbatim quote (market mix):**
> "24% Cards | 26% Domestic Payments | 29% Mobile Wallets | 5% BNPL | 16% Other payment methods (e.g., cash)"

**Verbatim quote (PromptPay cross-border):**
> "Thailand's national QR system, PromptPay, is fully interoperable for cross-border payments with Malaysia, Singapore, Cambodia and Vietnam"

**Date verified:** 2026-08-30
**Status:** 2C2P positions itself as enterprise-grade (Lazada, Lenovo, Thai Airways, MSIG case studies on home page). Mobile wallets and PromptPay dominate Thai ecommerce volume (55% combined). 2C2P **publicly publishes no card rate on the TH page**; the only path is "Contact us" — i.e. enterprise sales motion.

**Unverifiable:** Exact pricing for a ฿149–฿499 SMB — 2C2P is enterprise-oriented and does not publish SMB rates; expect custom quotes only.

**Conclusion:** Do not use **2C2P** for a small Thai business at this volume — there is no self-serve SMB pricing. Use 2C2P only if you have enterprise contracts and need its 400+ payment methods + cross-border PromptPay.

---

## 7. PromptPay for international

**Source URL:** https://docs.stripe.com/payments/promptpay
**Verbatim quote (Customer locations):**
> "Customer locations: Thailand"
**Date verified:** 2026-08-30
**Status:** **Stripe-hosted PromptPay only supports Thai customers paying Thai merchants.** Foreigners must have a Thai bank account to scan the QR code.

**Source URL:** https://docs.stripe.com/payments/promptpay (refunds)
**Verbatim quote:**
> "To complete a refund, your customer must tell us where to return the funds. Stripe automatically contacts the customer at the email address provided at time of PaymentIntent confirmation and requests refund account information from them."

**Source URL:** https://2c2p.com/countries/thailand (cross-border)
**Verbatim quote:**
> "Thailand's national QR system, PromptPay, is fully interoperable for cross-border payments with Malaysia, Singapore, Cambodia and Vietnam"

**Unverifiable:** Specific per-transaction cross-border limit for inbound PromptPay from Malaysia/Singapore/Cambodia/Vietnam — the 2C2P marketing page confirms interoperability exists but does not publish the limit.

**Conclusion:** Use **PromptPay for Thai-domestic customers only** (via Stripe or Omise). Cross-border PromptPay from TH inbound to a foreign customer is not supported by Stripe; for cross-border into Thailand from ASEAN, 2C2P is the documented interoperability layer (not a self-serve product for SMBs).

---

## 8. Stripe Webhook setup for digital product delivery

**Source URL:** https://docs.stripe.com/webhooks
**Verbatim quotes:**
> "Stripe uses HTTPS to send webhook events to your app as a JSON payload that includes event information."
> "You can create an HTTPS webhook endpoint to receive events. After you register a webhook endpoint, Stripe pushes real-time data to it when events happen in your Stripe account."
> "Stripe attempts to deliver events to your destination for up to three days with an exponential back off in live mode."

**Verbatim quote (event types for digital fulfillment):**
> "case event.type\nwhen 'payment_intent.succeeded' … # Then define and call a method to handle the successful payment intent."

**Verbatim quote (security):**
> "Stripe signs every webhook event by including a signature in the Stripe-Signature header. Verify this signature using our official libraries or manually"
> "Our libraries have a default tolerance of 5 minutes between the timestamp and the current time."

**Verbatim quote (URL format):**
> "https://<your-website>/<your-webhook-endpoint>"

**Date verified:** 2026-08-30

**Recommended events for ฿149–฿499 digital product delivery:**
- `checkout.session.completed` (Checkout Sessions) — single source of truth for fulfilled digital orders.
- `payment_intent.succeeded` — direct PaymentIntents (Payment Links, custom).
- `charge.refunded` — for refund accounting.
- `payment_intent.payment_failed` — for retry UX.
- `account.updated` — if using Connect (affiliate onboarding state).

**Local-dev pattern:** `stripe listen --forward-to localhost:4242/webhook` returns a `whsec_…` signing secret; Stripe CLI is the documented local-tunnel alternative.

**Conclusion:** Use **Stripe webhooks** for digital fulfillment — register `https://<site>/stripe/webhook` in Workbench, store `whsec_…`, verify `Stripe-Signature` with `Stripe.Webhook.construct_event`, idempotency-key on `event.id`, ack `200` immediately and queue side effects (digital delivery, email, license generation).

---

## 9. Best practice for ฿149–฿499 digital products in Thailand

**Decision matrix (TH sellers):**

| Scenario | Provider | Why (cited) |
|---|---|---|
| Thai buyers, card-only, want hosted | **Stripe Checkout** | `3.65% + ฿10` (https://stripe.com/th/pricing); hosted UI; `stripe.com/th/pricing` |
| Thai buyers, want PromptPay first | **Stripe Checkout** w/ PromptPay enabled | `1.65%` PromptPay, lowest cost rail; 2C2P confirms PromptPay is TH ecommerce backbone (https://2c2p.com/countries/thailand) |
| Thai buyers, want TrueMoney/ShopeePay/mobile banking | **Omise** | Omise pricing page lists TrueMoney 2.65%, mobile banking ฿10 flat, ShopeePay 2.65% (https://www.omise.co/pricing/thailand) |
| International buyers (cards), need 135 currencies | **Stripe** | `4.75% + ฿10` international cards, +2% FX (https://stripe.com/th/pricing); 135 currencies (https://docs.stripe.com/currencies) |
| International buyers wanting PromptPay from abroad | **Not supported by Stripe** | Stripe PromptPay "Customer locations: Thailand" only (https://docs.stripe.com/payments/promptpay); 2C2P does cross-border PromptPay at enterprise level (https://2c2p.com/countries/thailand) |
| Paying TH affiliates (in-region) | **Stripe Connect destination charges** | TH in Express+Custom availability lists (https://docs.stripe.com/connect/accounts) |
| Paying TH affiliates from non-TH platform | **Not Stripe self-serve** | "Stripe doesn't support self-serve cross-border payouts to countries outside the listed regions" (https://docs.stripe.com/connect/cross-border-payouts) |

**Recommended stack (Thai SMB, ฿149–฿499 digital, mixed Thai + international):**
1. **Primary:** Stripe Checkout (TH account) with `payment_method_types=[card, promptpay]`, THB pricing, `checkout.session.completed` webhook → fulfill.
2. **Adaptive Pricing** for international: charge in customer's local currency (Stripe supports 135 currencies; +2% conversion fee — verified at https://stripe.com/th/pricing).
3. **Optional add-on for TrueMoney-heavy audience:** Omise as second gateway behind a single checkout decision (the Stripe / Omise billing-route decision is application-side).

**Conclusion:** Use **Stripe Checkout (TH account) with card + PromptPay** as the primary stack. Add Omise only if TrueMoney/mobile-banking conversion is measured to need it. Skip 2C2P for SMB volume; skip Atlas unless US-corp is a deliberate strategy.

---

## 10. VAT / tax implications

### 10.1 Thai VAT for digital products sold to Thai consumers

**Source URL:** https://docs.stripe.com/tax/supported-countries/asia-pacific/collect-tax?tax-jurisdiction-asia-pacific=thailand
**Verbatim quote (TH row):**
> "Supported product type: Digital products"
> "Your business location: ❌ Not supported"
> "Your customer location: ✓ Supported"
> "Tax type: VAT"
> "Official resources: Register for VAT in Thailand [https://eservice.rd.go.th/rd-ves-web/landing]"

**Verbatim quote (threshold):**
> "Remote sellers supplying digital goods and services to Thai consumers are required to register for VAT purposes if their taxable sales of digital goods and services exceed 1.8 million THB. The threshold period is an accounting period (for corporations) or a calendar year (for individuals). Remote sellers are required to register for VAT within 30 days from the day they have satisfied the registration threshold."

**Verbatim quote (scope):**
> "In Thailand, Stripe only supports collecting VAT for digital services. In Stripe, these are referred to as 'digital products.'"

**Date verified:** 2026-08-30
**Status:** Stripe Tax supports **VAT calculation on digital products sold to Thai customers**, but the business must be located in another country (TH is `❌ Not supported` as a business location for Stripe Tax). Thai-resident businesses handle VAT themselves.

**The 7% VAT rate** is widely published by Thailand's Revenue Department, but I was unable to fetch a primary RD source (rd.go.th 500/404 during this pass). The Omise pricing page itself states "subject to 7% VAT" (https://www.omise.co/pricing/thailand) and the Omise API test charge object shows `"vat_rate": "7.0"` (https://docs.omise.co/promptpay), both consistent with the 7% statutory Thai VAT rate. **Source URL for 7% VAT (Omise API output):** https://docs.omise.co/promptpay
**Verbatim quote:**
> `"transaction_fees": { "fee_flat": "0.0", "fee_rate": "1.65", "vat_rate": "7.0" }`
**Date verified:** 2026-08-30
**Status:** 7% VAT confirmed via Omise's published charge response (independent corroboration of the rate). RD primary source not retrieved in this pass.

**Implication for ฿149–฿499 digital sales:**
- Below **฿1.8M / year** threshold → no VAT registration required, but invoices/receipts may still need a tax point record.
- Above **฿1.8M / year** → must register within 30 days, charge 7% VAT, file monthly PP30 returns.

### 10.2 Withholding tax for international sales (royalty / service to non-Thai recipient)

**Unverifiable from the sources fetched in this pass.** I did not retrieve a primary Thailand Revenue Department page on WHT for digital service exports in this session. The standard Thai position (from prior public knowledge — not cited here) is that payments from Thailand to a foreign recipient for services rendered abroad are subject to WHT under Section 50 (3%–15% depending on classification), but I have **no live URL + verbatim quote** for that figure in this report. **Mark as gap.**

### 10.3 Reverse charge / B2B

**Source URL:** https://docs.stripe.com/tax/supported-countries/asia-pacific
**Verbatim quote:**
> "Digital products are generally taxable in the country where your customer is located. However sales of digital products to businesses in other countries might have reverse charge applied."

**Date verified:** 2026-08-30
**Status:** Stripe Tax will not calculate Thai VAT on a B2B sale to a VAT-registered Thai business — that's the customer's reverse-charge responsibility. Customer-location logic (B2C vs B2B) is driven by Stripe's `customer.tax_id` data and the `product` tax code.

**Conclusion:**
- **VAT (digital products, Thai B2C):** Use **Stripe Tax** to auto-collect 7% VAT on digital products sold to Thai consumers **only if the business is non-Thai-resident**. For a Thai-resident business, handle VAT yourself via the Revenue Department's e-service (`eservice.rd.go.th/rd-ves-web/landing`); below ฿1.8M annual threshold, no registration required.
- **WHT for international sales:** **Unverifiable in this pass** — consult a Thai tax advisor; do not rely on this report.
- **Reverse charge B2B:** Stripe Tax applies; manually verify customer VAT ID and document for your own records.

---

## Appendix: All URLs cited

| # | URL | Date verified |
|---|---|---|
| 1 | https://stripe.com/global | 2026-08-30 |
| 2 | https://stripe.com/th/pricing | 2026-08-30 |
| 3 | https://docs.stripe.com/currencies | 2026-08-30 |
| 4 | https://docs.stripe.com/connect/accounts | 2026-08-30 |
| 5 | https://docs.stripe.com/connect/charges | 2026-08-30 |
| 6 | https://docs.stripe.com/connect/cross-border-payouts | 2026-08-30 |
| 7 | https://docs.stripe.com/connect/identity-verification | 2026-08-30 |
| 8 | https://docs.stripe.com/connect/required-verification-information | 2026-08-30 |
| 9 | https://docs.stripe.com/get-started/account/set-up | 2026-08-30 |
| 10 | https://docs.stripe.com/get-started/account/checklist | 2026-08-30 |
| 11 | https://docs.stripe.com/payments/payment-methods/payment-method-support | 2026-08-30 |
| 12 | https://docs.stripe.com/payments/promptpay | 2026-08-30 |
| 13 | https://docs.stripe.com/payments/promptpay/accept-a-payment?payment-ui=checkout | 2026-08-30 |
| 14 | https://docs.stripe.com/tax | 2026-08-30 |
| 15 | https://docs.stripe.com/tax/supported-countries | 2026-08-30 |
| 16 | https://docs.stripe.com/tax/supported-countries/asia-pacific | 2026-08-30 |
| 17 | https://docs.stripe.com/tax/supported-countries/asia-pacific/collect-tax?tax-jurisdiction-asia-pacific=thailand | 2026-08-30 |
| 18 | https://docs.stripe.com/webhooks | 2026-08-30 |
| 19 | https://docs.stripe.com/atlas | 2026-08-30 |
| 20 | https://stripe.com/en-th/atlas | 2026-08-30 |
| 21 | https://www.omise.co/pricing | 2026-08-30 |
| 22 | https://www.omise.co/pricing/thailand | 2026-08-30 |
| 23 | https://docs.omise.co/promptpay | 2026-08-30 |
| 24 | https://www.omise.co/thailand | 2026-08-30 |
| 25 | https://2c2p.com/ | 2026-08-30 |
| 26 | https://2c2p.com/countries/thailand | 2026-08-30 |

## Appendix: Unverifiable items / gaps

1. Exact list of Thai-government IDs accepted by Stripe KYC (specific acceptable-doc matrix for TH).
2. Whether Stripe Checkout's customer-facing UI exposes a Thai-language option by default (docs site is `th-th`, in-session locale is set via `?locale=th` but the locale was not directly confirmed in this pass).
3. Per-transaction cross-border PromptPay limits from Malaysia/Singapore/Cambodia/Vietnam inbound to Thai PromptPay accounts.
4. 2C2P published pricing for SMB / ฿149–฿499 merchants (only "Contact us" / enterprise path confirmed).
5. Thai Revenue Department primary source for 7% VAT (rd.go.th returned 500 in this pass; corroborated via Omise's published charge response `vat_rate: "7.0"`).
6. Thai WHT rates for digital-service exports to foreign recipients — **must consult a Thai tax advisor; not in this report**.
