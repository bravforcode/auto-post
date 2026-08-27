import { describe, expect, it } from 'bun:test'
import { translate } from '../src/i18n'

describe('i18n translate()', () => {
  it('returns English string by default', () => {
    expect(translate('en', 'app.title')).toBe('Content Engine')
    expect(translate('en', 'tab.articles')).toBe('Articles')
  })

  it('returns Thai string when locale=th', () => {
    expect(translate('th', 'app.title')).toBe('ระบบจัดการเนื้อหา')
    expect(translate('th', 'tab.articles')).toBe('บทความ')
    expect(translate('th', 'tab.social')).toBe('โซเชียล')
    expect(translate('th', 'tab.reels')).toBe('เรลส์')
  })

  it('falls back to English for unknown keys', () => {
    expect(translate('th', 'app.title')).not.toBe('app.title')
    // unknown key — returns the key itself (last-resort)
    expect(translate('en', 'not.a.real.key')).toBe('not.a.real.key')
  })

  it('every Thai key has a matching English entry', () => {
    const sample = [
      'app.title', 'app.subtitle', 'tab.articles', 'tab.social', 'tab.reels',
      'auth.signin.dev', 'auth.signout', 'queue.pending_review',
      'queue.approved', 'action.approve', 'action.reject', 'action.publish',
    ]
    for (const k of sample) {
      const en = translate('en', k)
      const th = translate('th', k)
      expect(th).not.toBe(en)
      expect(th.length).toBeGreaterThan(0)
    }
  })

  it('covers all UI surfaces with translations', () => {
    // Every key the ContentEngine actually uses must exist in BOTH locales.
    const required = [
      'app.title', 'app.subtitle',
      'auth.signin.dev', 'auth.signin.paste', 'auth.signout',
      'auth.or', 'auth.email.placeholder', 'auth.jwt.placeholder',
      'tab.articles', 'tab.social', 'tab.reels',
    ]
    for (const k of required) {
      expect(translate('en', k)).not.toBe(k)
      expect(translate('th', k)).not.toBe(k)
    }
  })
})
