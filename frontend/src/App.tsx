import { useState } from 'react'
import { AuthLoadingScreen, LoginScreen } from '@/components/auth/LoginScreen'
import { AuthProvider, useAuth } from '@/context/AuthContext'
import { BackendProvider } from '@/context/BackendContext'
import { WorkspacePage } from '@/pages/WorkspacePage'
import { createBackend } from '@/services'

function AppGate() {
  const { status, user } = useAuth()

  if (status === 'loading') return <AuthLoadingScreen />
  if (status === 'unauthenticated') return <LoginScreen />
  return <WorkspacePage key={user?.id ?? 'anonymous'} />
}

export function App() {
  const [backend] = useState(createBackend)

  return (
    <BackendProvider backend={backend}>
      <AuthProvider>
        <AppGate />
      </AuthProvider>
    </BackendProvider>
  )
}
