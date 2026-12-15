import { createContext, useContext } from 'react'

export interface AuthUser {
  email?: string
  name?: string
  [key: string]: unknown
}

export const AuthContext = createContext<AuthUser | null>(null)
export const useAuthUser = () => useContext(AuthContext)

export function userLabel(u: AuthUser | null): string {
  if (!u) return ''
  return String(u.name ?? u.email ?? u.username ?? u.user ?? 'Signed in')
}
