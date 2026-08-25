import { describe, expect, test } from 'bun:test'
import { can, roleFromToken } from '../src/roles'

describe('can() permission matrix (mirrors backend ROLE_PERMISSIONS)', () => {
  test('viewer: read only', () => {
    expect(can('viewer', 'read')).toBe(true)
    expect(can('viewer', 'approve')).toBe(false)
    expect(can('viewer', 'publish')).toBe(false)
    expect(can('viewer', 'create_keyword')).toBe(false)
  })
  test('editor: read+edit+create, no approve/publish/schedule', () => {
    expect(can('editor', 'edit_draft')).toBe(true)
    expect(can('editor', 'create_keyword')).toBe(true)
    expect(can('editor', 'approve')).toBe(false)
    expect(can('editor', 'reject')).toBe(false)
    expect(can('editor', 'publish')).toBe(false)
    expect(can('editor', 'schedule')).toBe(false)
  })
  test('approver: everything', () => {
    for (const p of ['read', 'edit_draft', 'create_keyword', 'approve', 'reject', 'publish', 'schedule']) {
      expect(can('approver', p)).toBe(true)
    }
  })
  test('null role -> nothing', () => {
    expect(can(null, 'read')).toBe(false)
    expect(can(undefined, 'approve')).toBe(false)
  })
})

/** Build an unsigned-style JWT (header.payload.sig) for decode testing. */
function fakeJwt(payload: object): string {
  const b64 = (o: object) => btoa(JSON.stringify(o)).replace(/=+$/, '')
  return `${b64({ alg: 'HS256' })}.${b64(payload)}.sig`
}

describe('roleFromToken', () => {
  test('decodes valid role claims', () => {
    expect(roleFromToken(fakeJwt({ sub: 'a@b', role: 'approver' }))).toBe('approver')
    expect(roleFromToken(fakeJwt({ sub: 'a@b', role: 'viewer' }))).toBe('viewer')
  })
  test('rejects garbage/unknown roles', () => {
    expect(roleFromToken('not-a-jwt')).toBeNull()
    expect(roleFromToken(fakeJwt({ role: 'superadmin' }))).toBeNull()
  })
})
