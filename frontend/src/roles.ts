/** RBAC permission matrix — mirrors backend/app/auth.py ROLE_PERMISSIONS. */

export type Role = 'viewer' | 'editor' | 'approver'

export const ROLE_PERMISSIONS: Record<Role, Set<string>> = {
  viewer: new Set(['read']),
  editor: new Set(['read', 'edit_draft', 'create_keyword']),
  approver: new Set([
    'read',
    'edit_draft',
    'create_keyword',
    'approve',
    'reject',
    'publish',
    'schedule',
  ]),
}

export function can(role: Role | null | undefined, permission: string): boolean {
  if (!role) return false
  return ROLE_PERMISSIONS[role]?.has(permission) ?? false
}

/** Decode JWT payload (no verification — display only; server enforces). */
export function roleFromToken(token: string): Role | null {
  try {
    const payload = JSON.parse(atob(token.split('.')[1].replace(/-/g, '+').replace(/_/g, '/')))
    const r = payload?.role
    return r === 'viewer' || r === 'editor' || r === 'approver' ? r : null
  } catch {
    return null
  }
}
