import type { Role } from '@/types/api'

export const ROLE_META: Record<
  Role,
  { label: string; shortLabel: string; description: string; department: string }
> = {
  viewer: {
    label: '门店员工',
    shortLabel: '员工',
    description: '查询 SOP、运营制度与被共享的门店文档',
    department: '门店运营 · 只读成员',
  },
  editor: {
    label: '运营编辑',
    shortLabel: '编辑',
    description: '上传文档、管理自己文档的共享与删除',
    department: '总部运营中心 · 知识运营',
  },
  admin: {
    label: '管理员',
    shortLabel: '管理员',
    description: '管理组织成员、文档与审计记录',
    department: '数字化运营部 · 组织管理',
  },
}

export const DEMO_USERS: Record<Role, { id: string; name: string }> = {
  viewer: { id: 'demo-viewer-01', name: '林晓' },
  editor: { id: 'demo-editor-01', name: '周宁' },
  admin: { id: 'demo-admin-01', name: '陈屿' },
}

export const ROLE_OPTIONS: Array<{ value: Role; label: string; hint: string }> = [
  { value: 'viewer', label: '门店员工', hint: '只读问答与共享文档' },
  { value: 'editor', label: '运营编辑', hint: '上传、共享与删除自己的文档' },
  { value: 'admin', label: '管理员', hint: '管理成员、文档、审计与运行指标' },
]

export function isRole(value: string): value is Role {
  return value === 'viewer' || value === 'editor' || value === 'admin'
}

export function canUpload(role: Role): boolean {
  return role === 'editor' || role === 'admin'
}

export function canRequestDelete(role: Role): boolean {
  return role === 'editor' || role === 'admin'
}

export function canShare(role: Role): boolean {
  return role === 'editor' || role === 'admin'
}

export function canViewAdmin(role: Role): boolean {
  return role === 'admin'
}

export function canManageUsers(role: Role): boolean {
  return role === 'admin'
}
