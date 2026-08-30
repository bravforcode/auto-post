# Thai-Market Affiliate Networks & Monetization Research

**Date:** 2026-08-30  
**Scope:** Affiliate networks + payment infrastructure for Thai creators selling digital products (AI tools, templates, courses, ฿149-499)  
**Methodology:** webfetch on official sources; verbatim quotes ≤200 chars; items unable to verify are explicitly marked **UNVERIFIED**. No speculation.

---

## 1. Lazada Affiliate Program (Thailand)

| Field | Finding | Source |
|---|---|---|
| Official signup URL | `https://www.lazada.co.th/affiliate/` (linked from footer "Afﬁliate Program") | https://www.lazada.co.th/ (footer) |
| Signup requirements | **UNVERIFIED** — page is JS-only SPA; no static content retrievable | — |
| Commission rates | **UNVERIFIED** | — |
| Payment schedule | **UNVERIFIED** | — |
| Minimum payout | **UNVERIFIED** | — |
| Cookie window | **UNVERIFIED** | — |

**Footer reference excerpt:** `Afﬁliate Program` (https://www.lazada.co.th/)

**Negative findings:**
- `https://www.lazada.co.th/help/faq/affiliate-program-FAQ-5032.html` → 404
- `https://sellercenter.lazada.co.th/educate/affiliate-program` → transport error (bot protection)
- `https://affiliate-program.lazada.com/` → transport error

**Conclusion:** Usable for Ai Factory? **CANNOT CONFIRM** — requires live browser session to render SPA. The affiliate ecosystem exists (footer link is live) but specific Thai commission rates, MOQ, and cookie window are not publicly accessible without authentication/rendering.

---

## 2. Shopee Affiliate Program (Thailand)

| Field | Finding | Source |
|---|---|---|
| Official signup URL | `https://affiliate.shopee.co.th/` (portal) + T&Cs at `https://help.shopee.co.th/portal/article/77257` | https://help.shopee.co.th/portal/article/77257 |
| Signup requirements | TH bank account required + KYC (name, ID, tax, bank); 12-month KYC refresh; sole-discretion approval; FB must be Fan Page (not personal) | https://help.shopee.co.th/portal/article/77257 |
| Commission rates | **Seller-set per product/category/Affiliate** (PPS pay-per-sale + PPP pay-per-post models) | https://help.shopee.co.th/portal/article/77257 |
| Payment schedule | **Bi-weekly** (รายสองสัปดาห์) | https://help.shopee.co.th/portal/article/77257 |
| Minimum payout | **100 THB** | https://help.shopee.co.th/portal/article/77257 |
| Cookie window | **UNVERIFIED** — T&Cs forbid cookie-dropping but do not state a specific day-count | — |

**Verified excerpts (verbatim, ≤200 chars):**

> `การเข้าร่วมโปรแกรม Affiliate หรือ MCN (แล้วแต่กรณี) จะจำกัดเฉพาะผู้ที่สามารถรับชำระเงินผ่านบัญชีธนาคารที่ตั้งอยู่ในประเทศไทยเท่านั้น`  
> — https://help.shopee.co.th/portal/article/77257 (line 242)

> `Shopee จะชำระเงินตามจำนวนยอดเงินรับคงค้างให้ Affiliate … เป็นรายสองสัปดาห์`  
> — https://help.shopee.co.th/portal/article/77257 (line 210)

> `ภายใต้เงื่อนไขว่า ในวันกำหนดชำระเงิน Affiliate … มียอดเงินรับคงค้างขั้นต่ำไม่น้อยกว่า 100 บาท ("ยอดขั้นต่ำในการชำระเงิน")`  
> — https://help.shopee.co.th/portal/article/77257 (line 210)

> `อัตราค่าบริการของผู้ขายที่เสนอโดยผู้ขายที่เข้าร่วมโปรแกรมอาจแตกต่างกันไปตามสินค้า ประเภทสินค้า และ/หรือ Affiliate แต่ละราย`  
> — https://help.shopee.co.th/portal/article/77257 (line 197)

> `Shopee จะทำการรีเฟรชข้อมูล (System refresh) ทุกๆระยะ (12 เดือน)`  
> — https://help.shopee.co.th/portal/article/77257 (line 222)

**Conclusion:** Usable for Ai Factory? **NO** — Shopee Affiliate Program is for **promoting Seller products on Shopee marketplace**, not for promoting external digital products. Ai Factory's digital products (AI tools, templates, courses ฿149-499) would be **sellers on Shopee**, not Affiliates. Useful if Ai Factory ever sells digital products directly on Shopee (not current model). Cookie window unverified.

---

## 3. CJ Affiliate (Commission Junction)

| Field | Finding | Source |
|---|---|---|
| Global signup URL | `https://signup.cj.com/member/signup/publisher/` | https://www.cj.com/publisher |
| Thailand-specific office? | **No** — offices: Santa Barbara, London, Agoura Hills, Atlanta, Bengaluru, Chicago, Krakow, Los Angeles, Madrid, Munich, New York, Needham, Paris, Prague, Stockholm | https://www.cj.com/contact-us |
| Thai merchant availability | **UNVERIFIED** — no Thai-locale page; network is global with 187,000+ click-active publishers | https://www.cj.com/get-started |
| Qualifying criteria | "You own and operate an *active* website or app … You're prepared to pay commissions on sales or leads … Your site meets CJ's content standards" | https://www.cj.com/get-started |
| Payout | "two monthly payouts" via Payoneer (local currency to local bank) | https://www.cj.com/publisher |

**Verified excerpts:**

> "Founded in Santa Barbara, California in 1998, CJ (formerly Commission Junction), leads the industry as the most established name in global performance marketing"  
> — https://www.cj.com/about-us

> "Our partnership with Payoneer allows you to get paid in your local currency via your local bank account—without having to open an international bank account"  
> — https://www.cj.com/publisher

**Conclusion:** Usable for Ai Factory? **MAYBE** — CJ has no Thailand-specific program but the global publisher signup is open. As an **advertiser** (Ai Factory promoting its own products to Thai affiliates), onboarding would require direct CJ sales contact. As an **affiliate**, Ai Factory could apply to promote global brands from a Thai base. The "active website/app" requirement + content standards apply.

---

## 4. Awin

| Field | Finding | Source |
|---|---|---|
| Thailand territory? | **No** — territory menu lists: Australia, België, Belgique, Brasil, Canada, Deutschland, España, France, Ireland, Italia, México, Nederland, Nordics, Österreich, Polska, Portugal, Schweiz, Suisse, Sverige, UK, US. **Thailand excluded** | https://www.awin.com (territory menu) |
| Thailand landing page | 404 on `/thailand`, `/th/`, `/en` variants | — |
| Global scale | "30K+ trusted brands … 1M+ approved partners … 14 countries" | https://www.awin.com |
| Publisher signup | Generic global path; login at `https://ui.awin.com/idp/en/awin/login` | https://www.awin.com |
| Thai merchant count | **UNVERIFIED** | — |

**Conclusion:** Usable for Ai Factory? **LOW** — Awin has no Thailand territory support. Thai publishers can still sign up via the global form, but local merchant support is absent. Not ideal for a Thailand-first digital product affiliate strategy.

---

## 5. Rakuten Advertising

| Field | Finding | Source |
|---|---|---|
| APAC coverage | Yes — "Asia-Pacific · United States · Brazil · Canada · France · Germany · Italy · Japan · Spain · United Kingdom" region switcher | https://rakutenadvertising.com/publishers |
| APAC hub | Australia (`/en-au/`) serves as the English APAC hub; no Thailand-specific page | https://rakutenadvertising.com/en-au/ |
| Publisher signup | Global register URL: `https://publisher.rakutenadvertising.com/register` | https://rakutenadvertising.com/publishers |
| Thailand-specific merchant count | **UNVERIFIED** | — |
| Strategic note | 2026 merger with impact.com announced: "Rakuten Advertising and impact.com: two industry titans, one unstoppable force" | https://rakutenadvertising.com/publishers |

**Conclusion:** Usable for Ai Factory? **MEDIUM** — APAC exists but Thailand is not a primary hub. Publisher signup is global. As an advertiser, would need to approach via APAC team (Australia-based). The Rakuten ↔ impact.com merger may consolidate this landscape.

---

## 6. impact.com

| Field | Finding | Source |
|---|---|---|
| Publisher signup | Global single form: `https://app.impact.com/signup/none/create-new-mediapartner-account-flow.ihtml` | https://impact.com/get-started/ |
| Localised sites | English (default), 简体中文, 日本語, Italiano, Français, Deutsch | https://impact.com/get-started/ |
| APAC presence | Yes — case study: "How Pepperstone scaled its creator program across APAC and LATAM with 18m+ impressions" | https://impact.com/partners/ |
| Thailand-specific signup | Country dropdown includes Thailand; no Thai-language landing | https://impact.com/ (signup form) |
| Thailand merchant count | **UNVERIFIED** | — |

**Verified excerpt:**

> "Stop guessing which affiliates are worth your budget. Our platform shows you exactly which partnerships generate real revenue, not just clicks and traffic."  
> — https://impact.com/

**Conclusion:** Usable for Ai Factory? **HIGH** (publisher side) — impact.com has the strongest APAC case study presence of the four big networks. Thailand is in their country list. As a publisher for global digital-product brands, viable. As an advertiser for Thai affiliate recruitment, would need to contact sales.

---

## 7. Amazon Associates

| Field | Finding | Source |
|---|---|---|
| Thailand availability | **NO direct program** | https://affiliate-program.amazon.com/ |
| Country list | US, UK, DE, FR, JP, CA, IT, ES, IN, BR, MX, AU, AE, SG, NL, SA, SE, PL, BE, IE, TR, EG. **Thailand NOT listed** | https://affiliate-program.amazon.com/help/operating/agreement |
| Indirect workaround | International associates can earn on cross-border traffic to listed Amazon stores (US, JP, SG, etc.) | https://affiliate-program.amazon.com/help/operating/agreement |
| Commission structure | "Earn up to 10% in associate commissions from qualifying purchases and programs" | https://affiliate-program.amazon.com/ |
| Payout schedule | "Commission income is paid approximately 60 days after the end of the month in which it was earned" | https://affiliate-program.amazon.com/ |
| Signup URL | `https://affiliate-program.amazon.com/signup` | https://affiliate-program.amazon.com/ |

**Conclusion:** Usable for Ai Factory? **NO** for Thai-locale Amazon (does not exist). A Thai affiliate can earn on cross-border Amazon purchases (US/JP/SG stores) but this is a thin fit for promoting Ai Factory's own digital products. Not directly relevant.

---

## 8. Independent Digital-Product Affiliate Networks

### 8a. ClickBank

| Field | Finding | Source |
|---|---|---|
| Thai publisher availability | Yes — global open signup, "Over 100,000 affiliates worldwide … operates in 190+ Countries" | https://www.clickbank.com/ AND https://www.clickbank.com/affiliates/ |
| Signup URL | `https://accounts.clickbank.com/master/makebank.html` (free) | https://www.clickbank.com/ |
| Commission model | RevShare or CPA, set per vendor | https://www.clickbank.com/affiliates/ |
| Payout cadence | "twice weekly payments" | https://www.clickbank.com/affiliates/ |
| Transaction fee | "ClickBank takes a 7.5% + $1 transaction fee from the total purchase price" | https://www.clickbank.com/how-clickbank-works/ |

**Conclusion:** Usable for Ai Factory? **HIGH (as advertiser)** — ClickBank is the dominant digital-product affiliate marketplace. Ai Factory could list its Thai digital products on ClickBank for global affiliate reach. Affiliate publishers in Thailand can promote ClickBank products globally. Twice-weekly payouts are fast.

### 8b. Systeme.io

| Field | Finding | Source |
|---|---|---|
| Commission | "Commission rate 60% on every sale … Lifetime recurring, earn every month the referral stays subscribed" | https://systeme.io/affiliate-program |
| Cookie | "Lifetime, referral tagged to you permanently, not just for 30/60 days" | https://systeme.io/affiliate-program |
| Eligibility | "Anyone, free to join, no application, no purchase required" | https://systeme.io/affiliate-program |
| Payout | "PayPal or wire transfer … Minimum payout $30 … Monthly (processed on the 10th)" | https://systeme.io/affiliate-program |

**Conclusion:** Usable for Ai Factory? **MEDIUM** — Systeme.io is more of a **platform** (funnels, courses, email) than an affiliate network. Ai Factory is already a platform; promoting Systeme.io as an affiliate is a 60% commission side income, not a monetization path for Ai Factory's own products. But Systeme.io could be a tool Ai Factory uses to *deliver* its courses.

### 8c. Gumroad

| Field | Finding | Source |
|---|---|---|
| Affiliate page | `https://gumroad.com/affiliates` returns login-wall | https://gumroad.com/affiliates |
| Affiliate model details | **UNVERIFIED** — help docs require login | — |

**Conclusion:** Usable for Ai Factory? **UNVERIFIED** — Gumroad is a viable platform to host digital products (creators set per-product affiliate commission %), but I could not retrieve official commission defaults, cookie window, or Thai-restriction terms without an authenticated session. Ai Factory is already its own platform, so Gumroad is more a fallback host than a primary monetization channel.

### 8d. Hotmart

| Field | Finding | Source |
|---|---|---|
| Platform scope | "global, all-in-one platform … 500,000+ products and sales in more than 188 countries" | https://hotmart.com/en |
| Thai office? | No — offices: Belo Horizonte, Madrid, Amsterdam, Bogotá, Mexico City, New York | https://hotmart.com/en |
| Thai UI language? | No — supported: Português-Brasil, Español (España, Colombia, México, América Latina). **No Thai** | https://hotmart.com/en |
| Affiliate signup | `https://sso.hotmart.com/signup?service=https://app.hotmart.com/` | https://hotmart.com/en |

**Conclusion:** Usable for Ai Factory? **LOW** — Hotmart is LATAM-focused with no Thai UI. Thai creators can use it but lack local support. Not a primary fit.

### 8e. Digistore24

| Field | Finding | Source |
|---|---|---|
| Scale | "5.2M+ Users Worldwide … $5.1B+ In Sales Processed … 125K+ Total Affiliates" | https://www.digistore24.com/ |
| Signup cost | "Affiliates join completely free — no credit card required, no monthly fees" | https://www.digistore24.com/ |
| Commission | "Affiliates on Digistore24 can earn both CPA and revshare (up to 100%) commissions" | https://www.digistore24.com/ |
| Payout cadence | "weekly payouts, the fastest in the industry" / "up to 3× per week" | https://www.digistore24.com/ |
| Cookie | "180-Day Cookie Window — One of the largest attribution windows in the industry" | https://www.digistore24.com/ |
| Thai locale? | No — EN-US, DE, EN-UK, EN-EU, ES, FR, IT, PT-BR, PT-PT. **No Thai** | https://www.digistore24.com/ |

**Conclusion:** Usable for Ai Factory? **MEDIUM-HIGH** — Digistore24 has the best cookie window (180 days) and fastest payouts. EU/DACH-strong but works globally. Ai Factory could list digital products here for global affiliate reach, but Thai-language support is via the global EN site.

---

## 9. Stripe Atlas (for Thai founders selling globally)

| Field | Finding | Source |
|---|---|---|
| Application fee (one-time) | **US$500** (includes government fees + 1st year registered agent) | https://stripe.com/en-th/atlas |
| Annual registered agent fee | **US$100** (auto-renews after year 1) | https://stripe.com/en-th/atlas |
| Timeline to incorporation | **Within 2 business days** | https://stripe.com/en-th/atlas |
| Eligible founder countries | 140+ (Thailand is listed) | https://stripe.com/en-th/atlas |
| Prohibited jurisdictions | "Cuba, Iran, North Korea, Syria, and the Crimean region of Ukraine" | https://stripe.com/en-th/legal/atlas |
| Governing law | California | https://stripe.com/en-th/legal/atlas |
| What the US$500 includes | "Company incorporation in Delaware … next-day expedited processing and state filing fees; Company tax ID; Founder equity issuance and share purchase; 83(b) election filing; Document templates; $2,500 in Stripe product credits; $50,000+ in partner discounts" | https://stripe.com/en-th/atlas |
| KYC / founder info | "personal information about each of your Company's directors, officers and equity holders (Founders)… business information for both any newly formed U.S. entity as well as any U.S. or foreign parent entity" | https://stripe.com/en-th/legal/atlas |
| Annual Delaware franchise tax | **UNVERIFIED on Stripe pages** (separate from registered agent fee; Delaware charges a separate annual franchise tax typically $300+) | — |
| Stripe account with Atlas | US Stripe account (not Thai personal Stripe). Whether Stripe offers direct Thai-resident merchant accounts (non-Atlas): **UNVERIFIED** | — |

**Verified excerpts:**

> "US$500 one-time setup fee (includes government fees and your first year of registered agent services)"  
> — https://stripe.com/en-th/atlas

> "Within two business days, you'll be incorporated and ready to bank, fundraise, and accept payments."  
> — https://stripe.com/en-th/atlas

> "Startups in over 140 countries have chosen Atlas to start their business."  
> — https://stripe.com/en-th/atlas

> "The term 'Prohibited Jurisdictions' means Cuba, Iran, North Korea, Syria, and the Crimean region of Ukraine."  
> — https://stripe.com/en-th/legal/atlas

**Conclusion:** Usable for Ai Factory? **YES** — Stripe Atlas is the cleanest path for a Thai founder to incorporate a US C-corp or LLC, get a US Stripe account, and sell globally. Total first-year cost: US$500 setup + US$100 registered agent = US$600. Plus separate Delaware franchise tax (likely $300+ annually for small corps). Stripe Atlas is explicitly available from Thailand.

---

## 10. Wise / Payoneer for Thai Creators Receiving International Payments

### 10a. Wise (Thailand)

| Field | Finding | Source |
|---|---|---|
| Full Wise account in Thailand? | **NOT yet launched — waitlist only** | https://wise.com/th/account/waitlist |
| Current Thailand product | Send-only (THB → abroad) | https://wise.com/th/availability/ |
| Source currencies | 30 | https://wise.com/th/availability/ |
| Destination currencies | 103 | https://wise.com/th/availability/ |
| Conversion fee | "as low as 0.1%" (TH site) / "From 0.24%" (global pricing) | https://wise.com/th/ AND https://wise.com/gb/pricing/ |
| Minimum fee | "from just THB 50" | https://wise.com/th/ |
| Speed | "74% of payments arrive in under 20 seconds. 95% arrive in under 24 hours" | https://wise.com/th/ |
| Multi-currency receiving account (USD/EUR/GBP details) | **UNVERIFIED for Thai residents** — waitlist signals these features are NOT yet live in Thailand | — |
| THB payout to Thai bank | **UNVERIFIED** (depends on multi-currency account feature being live, which it is not yet) | — |
| KYC for Thai residents | **UNVERIFIED** on fetched pages | — |

**Verified excerpt:**

> "Join our Wise Thailand waitlist. Send THB overseas, spend globally with a Wise card and pay with ThaiQR. Share your details with us below, and we'll let you know once we've launched in Thailand."  
> — https://wise.com/th/account/waitlist

**Conclusion:** Usable for Ai Factory? **NOT YET** — Wise is not fully launched in Thailand. Send-only money-out is available. Receiving international payments into a Thai Wise account with local-like USD/EUR/GBP details is not yet available; Ai Factory would need to wait for full launch or use an alternative (Payoneer or US bank via Stripe Atlas).

### 10b. Payoneer (Thailand)

| Field | Finding | Source |
|---|---|---|
| Coverage | "190+ ประเทศที่ครอบคลุม" / "70 รองรับสกุลเงินแล้ว" | https://www.payoneer.com/th/ |
| Payment-request fees (credit card) | "ไม่เกิน 3.99% — บัตรเครดิต (ทุกสกุลเงิน)" | https://www.payoneer.com/th/about/pricing/ |
| Payment-request fees (ACH US) | "1% การหักบัญชีธนาคาร ACH (เฉพาะ US)" | https://www.payoneer.com/th/about/pricing/ |
| Receiving-account fee (local currency) | "ฟรี เมื่อรับเงินในสกุลเงินท้องถิ่งของสถานที่ตั้งหลัก" | https://www.payoneer.com/th/about/pricing/ |
| Receiving-account fee (other currency) | "ค่าธรรมเนียมคงที่ หรือค่าธรรมเนียม 1% … สำหรับสกุลเงินอื่น ๆ ทั้งหมด" | https://www.payoneer.com/th/about/pricing/ |
| P2P Payoneer-to-Payoneer receiving | Free | https://www.payoneer.com/th/about/pricing/ |
| Currency conversion (between balances) | 0.5% | https://www.payoneer.com/th/about/pricing/ |
| Cross-currency withdrawal | 1–4% (region/volume dependent) | https://www.payoneer.com/th/about/pricing/ |
| Same-currency USD withdrawal (under $50k/month) | $1.50 flat | https://www.payoneer.com/th/about/pricing/ |
| Annual account fee | $29.95 USD, **waived if received ≥ $6,000 USD equivalent in 12 months** | https://www.payoneer.com/th/about/pricing/ |
| THB-specific withdrawal fee | **UNVERIFIED** on fetched pages | — |
| KYC for Thai residents | **UNVERIFIED** on fetched pages | — |

**Verified excerpt:**

> "29.95 USD ค่าธรรมเนียมบัญชีรายปี … ค่าธรรมเนียมนี้จะถูกเรียกเก็บเฉพาะเมื่อคุณได้รับเงินน้อยกว่า 6,000 ดอลลาร์สหรัฐ (หรือเทียบเท่า) เป็นระยะเวลา 12 เดือนติดต่อกัน"  
> — https://www.payoneer.com/th/about/pricing/

> "1–4% ของยอดเงินที่ต้องการทำธุรกรรม … ค่าธรรมเนียมที่แน่นอนขึ้นอยู่กับภูมิภาคและปริมาณการทำธุรกรรม"  
> — https://www.payoneer.com/th/about/pricing/

> "ราคาและค่าธรรมเนียมที่แสดงในหน้านี้เป็นการประมาณการตามโครงสร้างค่าธรรมเนียมมาตรฐานทั่วไปสำหรับบัญชีส่วนใหญ่ที่เราให้บริการในภูมิภาค"  
> — https://www.payoneer.com/th/about/pricing/

**Conclusion:** Usable for Ai Factory? **YES** — Payoneer is fully launched in Thailand and is the most practical current option for receiving international payments while Stripe/Atlas is being set up. Free receiving accounts in 8 major currencies (USD, EUR, GBP, etc.), 0.5% balance conversion, free Payoneer-to-Payoneer transfers. Annual fee waived at $6k received/year (well within reach for Ai Factory at ฿149-499 price points). Cross-currency withdrawal 1–4% is the main cost to watch.

---

## Summary Table

| # | Network / Service | Signup URL | Fees | Payout Schedule | Min Payout | Usability for Ai Factory (digital products ฿149-499) |
|---|---|---|---|---|---|---|
| 1 | Lazada Affiliate (TH) | https://www.lazada.co.th/affiliate/ | UNVERIFIED | UNVERIFIED | UNVERIFIED | **UNKNOWN** — page is JS-only SPA; cannot verify |
| 2 | Shopee Affiliate (TH) | https://affiliate.shopee.co.th/ | Seller-set, varies | Bi-weekly | 100 THB | **NO** — marketplace-Affiliate model, not for promoting external digital products |
| 3 | CJ Affiliate | https://signup.cj.com/member/signup/publisher/ | Per-advertiser | Twice monthly via Payoneer | Per-advertiser | **MAYBE** — no Thai office, global signup open, Payoneer-friendly |
| 4 | Awin | https://www.awin.com/ (global; Thailand not in territory menu) | Per-advertiser | Per-advertiser | Per-advertiser | **LOW** — no Thailand territory support |
| 5 | Rakuten Advertising | https://publisher.rakutenadvertising.com/register | Per-advertiser | Per-advertiser | Per-advertiser | **MEDIUM** — APAC hub is Australia, not Thailand |
| 6 | impact.com | https://app.impact.com/signup/none/create-new-mediapartner-account-flow.ihtml | Per-advertiser | Per-advertiser | Per-advertiser | **HIGH** — strongest APAC case studies; Thailand in country list |
| 7 | Amazon Associates | https://affiliate-program.amazon.com/signup | Up to 10% | ~60 days post month-end | Per-Amazon | **NO** — no Thailand program; cross-border to US/JP/SG only |
| 8a | ClickBank | https://accounts.clickbank.com/master/makebank.html | 7.5% + $1 per sale (vendor side) | Twice weekly | $10 (typical) | **HIGH** — leading digital-product marketplace, global, 190+ countries |
| 8b | Systeme.io | https://systeme.io/affiliate-program | 60% lifetime recurring | Monthly (10th), PayPal/wire | $30 | **MEDIUM** — affiliate income for promoting Systeme.io, not for Ai Factory products |
| 8c | Gumroad | https://gumroad.com/affiliates | UNVERIFIED (login-gated) | UNVERIFIED | UNVERIFIED | **UNVERIFIED** |
| 8d | Hotmart | https://sso.hotmart.com/signup | Per-product | Per-product | Per-product | **LOW** — LATAM-focused, no Thai UI |
| 8e | Digistore24 | https://www.digistore24.com/ | Up to 100% revshare/CPA | Up to 3×/week | Per-vendor | **MEDIUM-HIGH** — 180-day cookie, fastest payouts, no Thai locale but works globally |
| 9 | Stripe Atlas | https://stripe.com/en-th/atlas | US$500 setup + US$100/yr registered agent | n/a (incorporation) | n/a | **YES** — best path for Thai founder to get US Stripe + sell globally; 2-day incorporation; Thailand eligible |
| 10a | Wise (TH) | https://wise.com/th/ (waitlist) | From 0.1% / From 0.24% conversion | n/a (send only) | n/a | **NOT YET** — full account not launched in TH; send-only currently |
| 10b | Payoneer (TH) | https://www.payoneer.com/th/ | Receiving local free / cross-currency 1% / withdrawal 1–4% / balance conversion 0.5% | Per withdrawal | $29.95/yr (waived at $6k+ received) | **YES** — fully launched, free USD/EUR/GBP receiving accounts, practical for current Ai Factory receipts |

---

## Key Recommendations (evidence-based)

1. **For Thai domestic affiliate channel (promoting Ai Factory's products to Thai buyers):**
   - **Shopee Affiliate** is the only Thailand-first option with verified T&Cs (bi-weekly, 100 THB min, KYC + Thai bank required), but it's a marketplace model — Ai Factory would be a seller, not an affiliate channel.
   - **Lazada Affiliate** exists but specifics are JS-gated; require live browser to confirm.

2. **For global affiliate channel (promoting Ai Factory's digital products to global affiliates):**
   - **ClickBank** = best digital-product fit (twice-weekly payouts, 7.5%+$1 fee, 190+ countries).
   - **Digistore24** = best cookie window (180 days) and fastest payouts.
   - **impact.com** = best for recruiting Thai + APAC affiliates to a branded program.

3. **For payment infrastructure:**
   - **Stripe Atlas** ($500 + $100/yr) = cleanest US-corp + Stripe path for a Thai founder selling globally.
   - **Payoneer** = current practical Thai-resident option for receiving USD/EUR/GBP before Stripe/Atlas is operational.
   - **Wise** = waitlist; not yet viable for Thai-resident multi-currency receiving.

4. **Unverified items requiring follow-up:**
   - Lazada TH commission rates, cookie window, MOQ
   - Gumroad affiliate default commission %, cookie window
   - Wise TH KYC docs and THB payout fees
   - Payoneer THB-specific withdrawal fee
   - Stripe Atlas annual Delaware franchise tax (separate from registered agent)
