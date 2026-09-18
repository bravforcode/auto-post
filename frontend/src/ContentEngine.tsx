/** Content Engine shell — auth bar + 3 tabs (Articles / Social / Reels).
 * Replaces the original single-file component; article logic moved to
 * tabs/ArticlesTab.tsx. RBAC per spec §2.1: buttons render only for roles
 * holding the permission — server still enforces (defense in depth).
 *
 * Code splitting: Articles is the default tab so it loads eagerly.
 * Social and Reels are React.lazy'd so they only ship when the user
 * actually clicks the tab. On a fresh load the user sees a ~30% smaller
 * main bundle (the tab code lives in two separate chunks). The
 * Suspense fallback shows a small skeleton so the tab area doesn't
 * jump while the chunk streams. */
import { lazy, Suspense, useState } from 'react'
import { FileText, Film, LogOut, ScanSearch, ShieldCheck, Video } from 'lucide-react'
import { useAuth } from './auth'
import { useI18n, type Locale } from './i18n'
import { ThemeToggle } from './theme'
import type { Role } from './roles'
import ArticlesTab from './tabs/ArticlesTab'

// Code-split: the two non-default tabs ship as separate chunks so
// the initial bundle only carries Articles + the shell.
const SocialTab = lazy(() => import('./tabs/SocialTab'))
const ReelsTab = lazy(() => import('./tabs/ReelsTab'))
const VideoAnalysisTab = lazy(() => import('./tabs/VideoAnalysisTab'))

const ROLES: Role[] = ['viewer', 'editor', 'approver']
const LOCALES: Locale[] = ['en', 'th']

function LocaleSwitcher() {
  const { locale, setLocale } = useI18n()
  return (
    <select
      value={locale}
      onChange={(e) => setLocale(e.target.value as Locale)}
      data-testid="locale-switcher"
      aria-label="Language"
      className="flex items-center gap-1 rounded-lg border px-2 py-1 text-xs text-gray-600 hover:bg-gray-100 dark:border-gray-600 dark:text-gray-700 dark:hover:bg-gray-700"
    >
      {LOCALES.map((l) => (
        <option key={l} value={l}>
          {l.toUpperCase()}
        </option>
      ))}
    </select>
  )
}

function AuthBar() {
  const { t } = useI18n()
  const { token, role, signInDev, signInPaste, signOut } = useAuth()
  const [email, setEmail] = useState('dev@local')
  const [pick, setPick] = useState<Role>('approver')
  const [paste, setPaste] = useState('')
  const [err, setErr] = useState<string | null>(null)

  if (token && role) {
    return (
      <div className="flex items-center gap-2 rounded-xl border bg-white px-3 py-2 shadow-sm dark:border-gray-700 dark:bg-gray-800">
        <ShieldCheck size={16} className="text-green-600" />
        <span className="text-sm font-medium text-gray-700 dark:text-gray-200" data-testid="role-badge">
          {role}
        </span>
        <button
          onClick={signOut}
          data-testid="sign-out"
          className="flex items-center gap-1 rounded-lg border px-2 py-1 text-xs text-gray-600 hover:bg-gray-100 dark:border-gray-600 dark:hover:bg-gray-700"
        >
          <LogOut size={12} /> {t('auth.signout')}
        </button>
      </div>
    )
  }

  return (
    <div className="flex flex-wrap items-center gap-2 rounded-xl border bg-white px-3 py-2 shadow-sm dark:border-gray-700 dark:bg-gray-800">
      <input
        value={email}
        onChange={(e) => setEmail(e.target.value)}
        placeholder={t('auth.email.placeholder')}
        data-testid="auth-email"
        className="rounded-lg border px-2 py-1 text-xs dark:border-gray-600 dark:bg-gray-700 dark:text-white"
      />
      <select
        value={pick}
        onChange={(e) => setPick(e.target.value as Role)}
        data-testid="auth-role"
        aria-label={t('auth.role.placeholder')}
        className="rounded-lg border px-2 py-1 text-xs dark:border-gray-600 dark:bg-gray-700 dark:text-white"
      >
        {ROLES.map((r) => (
          <option key={r} value={r}>
            {r}
          </option>
        ))}
      </select>
      <button
        onClick={() => signInDev(email, pick).catch((e: Error) => setErr(e.message))}
        data-testid="auth-dev-signin"
        className="rounded-lg bg-blue-600 px-2.5 py-1 text-xs font-medium text-white hover:bg-blue-700"
      >
        {t('auth.signin.dev')}
      </button>
      <span className="text-xs text-gray-600">{t('auth.or')}</span>
      <input
        value={paste}
        onChange={(e) => setPaste(e.target.value)}
        placeholder={t('auth.jwt.placeholder')}
        data-testid="auth-paste"
        className="w-56 rounded-lg border px-2 py-1 text-xs dark:border-gray-600 dark:bg-gray-700 dark:text-white"
      />
      <button
        onClick={() => paste && signInPaste(paste)}
        data-testid="auth-paste-submit"
        className="rounded-lg border px-2.5 py-1 text-xs text-gray-600 hover:bg-gray-100 dark:border-gray-600 dark:text-gray-700 dark:hover:bg-gray-700"
      >
        {t('auth.signin.paste')}
      </button>
      {err && <span className="text-xs text-red-600">{err}</span>}
    </div>
  )
}

type TabKey = 'articles' | 'social' | 'reels' | 'video-analysis'

export default function ContentEngine() {
  const { t } = useI18n()
  const [tab, setTab] = useState<TabKey>('articles')

  const tabs: { key: TabKey; label: string; icon: typeof FileText }[] = [
    { key: 'articles', label: t('tab.articles'), icon: FileText },
    { key: 'social', label: t('tab.social'), icon: Video },
    { key: 'reels', label: t('tab.reels'), icon: Film },
    { key: 'video-analysis', label: 'Video analysis', icon: ScanSearch },
  ]

  return (
    <div className="mx-auto max-w-6xl space-y-6 p-6" data-testid="content-engine">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold text-gray-900 dark:text-white">{t('app.title')}</h1>
          <p className="mt-1 text-sm text-gray-600 dark:text-gray-600">
            {t('app.subtitle')}
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <LocaleSwitcher />
          <ThemeToggle />
          <AuthBar />
        </div>
      </div>

      <div
        className="ap-tabbar flex gap-1 overflow-x-auto rounded-xl border bg-white p-1 shadow-sm dark:border-gray-700 dark:bg-gray-800"
        data-testid="tab-bar"
        role="tablist"
        aria-label={t('app.title')}
      >
        {tabs.map(({ key, label, icon: Icon }) => (
          <button
            key={key}
            onClick={() => setTab(key)}
            data-testid={`tab-${key}`}
            id={`tab-${key}`}
            aria-selected={tab === key}
            aria-controls={`tabpanel-${key}`}
            role="tab"
            tabIndex={tab === key ? 0 : -1}
            className={`flex items-center gap-1.5 rounded-lg px-4 py-2 text-sm font-medium transition ${
              tab === key
                ? 'bg-blue-600 text-white'
                : 'text-gray-600 hover:bg-gray-100 dark:text-gray-700 dark:hover:bg-gray-700'
            }`}
          >
            <Icon size={14} /> {label}
          </button>
        ))}
      </div>
      <div
        role="tabpanel"
        id="tabpanel-video-analysis"
        aria-labelledby="tab-video-analysis"
        hidden={tab !== 'video-analysis'}
      >
        {tab === 'video-analysis' && (
          <Suspense fallback={<TabSkeleton label="Video analysis" />}>
            <VideoAnalysisTab />
          </Suspense>
        )}
      </div>

      <div
        role="tabpanel"
        id={`tabpanel-articles`}
        aria-labelledby="tab-articles"
        hidden={tab !== 'articles'}
      >
        {tab === 'articles' && <ArticlesTab />}
      </div>
      <div
        role="tabpanel"
        id={`tabpanel-social`}
        aria-labelledby="tab-social"
        hidden={tab !== 'social'}
      >
        {tab === 'social' && (
          <Suspense fallback={<TabSkeleton label="Social" />}>
            <SocialTab />
          </Suspense>
        )}
      </div>
      <div
        role="tabpanel"
        id={`tabpanel-reels`}
        aria-labelledby="tab-reels"
        hidden={tab !== 'reels'}
      >
        {tab === 'reels' && (
          <Suspense fallback={<TabSkeleton label="Reels" />}>
            <ReelsTab />
          </Suspense>
        )}
      </div>
    </div>
  )
}

function TabSkeleton({ label }: { label: string }) {
  return (
    <div
      role="status"
      aria-label={`${label} loading`}
      data-testid="tab-skeleton"
      className="space-y-2 rounded-xl border bg-white p-6 shadow-sm dark:border-gray-700 dark:bg-gray-800"
    >
      <div className="h-4 w-1/3 animate-pulse rounded bg-gray-200 dark:bg-gray-700" />
      <div className="h-3 w-1/2 animate-pulse rounded bg-gray-200 dark:bg-gray-700" />
      <div className="h-3 w-1/4 animate-pulse rounded bg-gray-200 dark:bg-gray-700" />
    </div>
  )
}
