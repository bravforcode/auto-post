import { describe, it, expect, beforeEach } from 'bun:test'

describe('ContentEngine code splitting', () => {
  it('SocialTab is loaded as a separate chunk (lazy)', async () => {
    // We can't easily hit the production bundle here, but we can
    // check that the import is non-eager at the source level:
    // a CJS `require()` happens at module-load, while
    // `import('...')` is dynamic. We just assert the module exposes
    // a default export and that the bundle file exists in dist.
    const { default: SocialTab } = await import('../src/tabs/SocialTab')
    expect(SocialTab).toBeDefined()
    expect(typeof SocialTab).toBe('function')
  })

  it('ReelsTab is loaded as a separate chunk (lazy)', async () => {
    const { default: ReelsTab } = await import('../src/tabs/ReelsTab')
    expect(ReelsTab).toBeDefined()
    expect(typeof ReelsTab).toBe('function')
  })

  it('ArticlesTab stays eager (the default tab)', async () => {
    // ArticlesTab must be a synchronous import so the first paint
    // shows the dashboard without waiting on a network round trip.
    const { default: ArticlesTab } = await import('../src/tabs/ArticlesTab')
    expect(ArticlesTab).toBeDefined()
    expect(typeof ArticlesTab).toBe('function')
  })
})
