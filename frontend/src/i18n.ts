/** Lightweight i18n — two namespaces (en, th) with localStorage persistence.
 *
 * The UI is hardcoded English; this module centralises the strings so a Thai
 * reviewer (the user is Thai per the agent contract) can read "Pending Review"
 * as "รอดำเนินการ" without us having to drag in i18next + ICU plurals for
 * what is currently ~30 strings.
 *
 * Usage:
 *   const { t, locale, setLocale } = useI18n()
 *   <h1>{t('app.title')}</h1>
 *   <button onClick={() => setLocale('th')}>TH</button>
 */
import { useCallback, useMemo, useState } from 'react'

export type Locale = 'en' | 'th'
const STORAGE_KEY = 'ap_locale'
const DEFAULT_LOCALE: Locale = 'en'

type Dict = Record<string, string>

const en: Dict = {
  'app.title': 'Content Engine',
  'app.subtitle': 'Approval queue & publishing — articles, social posts, reels',
  'auth.signin.dev': 'Get dev token',
  'auth.signin.paste': 'Use token',
  'auth.signout': 'Sign out',
  'auth.or': 'or',
  'auth.email.placeholder': 'email',
  'auth.role.placeholder': 'role',
  'auth.jwt.placeholder': 'paste JWT',
  'tab.articles': 'Articles',
  'tab.social': 'Social',
  'tab.reels': 'Reels',
  'stats.articles_published': 'Articles Published',
  'stats.traffic_30d': 'Traffic (30d)',
  'stats.affiliate_clicks_30d': 'Affiliate Clicks (30d)',
  'stats.revenue_30d': 'Revenue (30d)',
  'queue.pending_review': 'Pending Review',
  'queue.pending_review.empty': 'No drafts pending review. Pipeline is clear ✓',
  'queue.approved': 'Approved — ready to publish',
  'queue.published': 'Recently Published',
  'queue.published.empty': 'No published articles yet.',
  'queue.social.empty': 'No social posts yet.',
  'queue.reels.empty': 'No reels yet.',
  'action.approve': 'Approve',
  'action.reject': 'Reject',
  'action.publish': 'Publish',
  'action.schedule': 'Schedule',
  'label.published': 'published',
  'label.scheduled': 'scheduled',
  'label.scheduled_at': 'scheduled',
}

const th: Dict = {
  'app.title': 'ระบบจัดการเนื้อหา',
  'app.subtitle': 'คิวอนุมัติและเผยแพร่ — บทความ โพสต์โซเชียล เรลส์',
  'auth.signin.dev': 'ขอ dev token',
  'auth.signin.paste': 'ใช้ token',
  'auth.signout': 'ออกจากระบบ',
  'auth.or': 'หรือ',
  'auth.email.placeholder': 'อีเมล',
  'auth.role.placeholder': 'บทบาท',
  'auth.jwt.placeholder': 'วาง JWT',
  'tab.articles': 'บทความ',
  'tab.social': 'โซเชียล',
  'tab.reels': 'เรลส์',
  'stats.articles_published': 'บทความที่เผยแพร่',
  'stats.traffic_30d': 'ทราฟฟิก (30 วัน)',
  'stats.affiliate_clicks_30d': 'คลิก Affiliate (30 วัน)',
  'stats.revenue_30d': 'รายได้ (30 วัน)',
  'queue.pending_review': 'รอตรวจทาน',
  'queue.pending_review.empty': 'ไม่มีบทความรอตรวจ — ไปป์ไลน์ว่าง ✓',
  'queue.approved': 'อนุมัติแล้ว — พร้อมเผยแพร่',
  'queue.published': 'เผยแพร่ล่าสุด',
  'queue.published.empty': 'ยังไม่มีบทความที่เผยแพร่',
  'queue.social.empty': 'ยังไม่มีโพสต์โซเชียล',
  'queue.reels.empty': 'ยังไม่มีเรลส์',
  'action.approve': 'อนุมัติ',
  'action.reject': 'ปฏิเสธ',
  'action.publish': 'เผยแพร่',
  'action.schedule': 'ตั้งเวลา',
  'label.published': 'เผยแพร่',
  'label.scheduled': 'ตั้งเวลา',
  'label.scheduled_at': 'ตั้งเวลา',
}

const dictionaries: Record<Locale, Dict> = { en, th }

function readStoredLocale(): Locale {
  if (typeof window === 'undefined') return DEFAULT_LOCALE
  const v = window.localStorage?.getItem(STORAGE_KEY)
  if (v === 'en' || v === 'th') return v
  // First-run: pick from <html lang> if available, else default.
  const htmlLang = document.documentElement.lang
  if (htmlLang === 'th') return 'th'
  return DEFAULT_LOCALE
}

export function translate(locale: Locale, key: string): string {
  return dictionaries[locale][key] ?? dictionaries.en[key] ?? key
}

export interface I18n {
  t: (key: string) => string
  locale: Locale
  setLocale: (next: Locale) => void
}

export function useI18n(): I18n {
  const [locale, setLocaleState] = useState<Locale>(DEFAULT_LOCALE)

  // Sync from storage on first render (after mount so window is available).
  // In SSR/happydom the global window may be missing — guard with typeof.
  const initial = useMemo(() => {
    if (typeof window === 'undefined') return DEFAULT_LOCALE
    return readStoredLocale()
  }, [])

  if (locale !== initial && initial !== DEFAULT_LOCALE) {
    setLocaleState(initial)
  }

  const setLocale = useCallback((next: Locale) => {
    setLocaleState(next)
    if (typeof window !== 'undefined') {
      try {
        window.localStorage?.setItem(STORAGE_KEY, next)
      } catch {
        /* private mode — fall through */
      }
    }
  }, [])

  const t = useCallback((key: string) => translate(locale, key), [locale])
  return { t, locale, setLocale }
}
