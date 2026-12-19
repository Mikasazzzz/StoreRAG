import { createContext, useContext, type PropsWithChildren } from 'react'
import type { WorkspaceBackend } from '@/types/workspace'

const BackendContext = createContext<WorkspaceBackend | null>(null)

export function BackendProvider({
  backend,
  children,
}: PropsWithChildren<{ backend: WorkspaceBackend }>) {
  return <BackendContext.Provider value={backend}>{children}</BackendContext.Provider>
}

export function useBackend(): WorkspaceBackend {
  const backend = useContext(BackendContext)
  if (!backend) {
    throw new Error('useBackend 必须在 BackendProvider 内使用')
  }
  return backend
}
