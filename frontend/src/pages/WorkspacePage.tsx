import { useEffect, useMemo, useRef, useState } from 'react'
import {
  FlaskConical,
  Menu,
  PanelRight,
  PlugZap,
  SquarePen,
} from 'lucide-react'
import { AdminDrawer, type AdminTab } from '@/components/admin/AdminDrawer'
import { BrandMark } from '@/components/brand/Brand'
import { Badge } from '@/components/common/Badge'
import { Button } from '@/components/common/Button'
import { Drawer } from '@/components/common/Drawer'
import { ChatPanel } from '@/components/chat/ChatPanel'
import { EvidencePanel } from '@/components/evidence/EvidencePanel'
import { HistoryDrawer } from '@/components/history/HistoryDrawer'
import { DeleteDocumentDialog } from '@/components/knowledge/DeleteDocumentDialog'
import { KnowledgeDrawer } from '@/components/knowledge/KnowledgeDrawer'
import { Sidebar, type WorkspaceSection } from '@/components/layout/Sidebar'
import { canViewAdmin } from '@/config/roles'
import { useBackend } from '@/context/BackendContext'
import { useAuth } from '@/context/AuthContext'
import { useChatSessions } from '@/hooks/useChatSessions'
import { evidenceKey, useEvidence } from '@/hooks/useEvidence'
import { useMediaQuery } from '@/hooks/useMediaQuery'
import { shortId } from '@/lib/format'
import type { DocumentItem, Role } from '@/types/api'

export function WorkspacePage() {
  const backend = useBackend()
  const { user, changeDemoRole, logout } = useAuth()
  const chat = useChatSessions(backend, user?.id ?? 'anonymous')
  const isWide = useMediaQuery('(min-width: 1280px)')

  const [activeSection, setActiveSection] = useState<WorkspaceSection>('chat')
  const [navOpen, setNavOpen] = useState(false)
  const [knowledgeOpen, setKnowledgeOpen] = useState(false)
  const [knowledgeDocumentId, setKnowledgeDocumentId] = useState<string | null>(null)
  const [knowledgeRefreshKey, setKnowledgeRefreshKey] = useState(0)
  const [historyOpen, setHistoryOpen] = useState(false)
  const [adminOpen, setAdminOpen] = useState(false)
  const [adminTab, setAdminTab] = useState<AdminTab>('audit')
  const [evidenceOpen, setEvidenceOpen] = useState(false)
  const [deleteTarget, setDeleteTarget] = useState<DocumentItem | null>(null)
  const [evidenceMessageId, setEvidenceMessageId] = useState<string | null>(null)
  const [selectedSourceKey, setSelectedSourceKey] = useState<string | null>(null)

  const messages = chat.activeMessages
  const latestEvidenceMessage = useMemo(
    () =>
      [...messages]
        .reverse()
        .find(
          (message) =>
            message.role === 'assistant' &&
            message.status === 'done' &&
            (message.sources?.length ?? 0) > 0,
        ),
    [messages],
  )

  const autoEvidenceRef = useRef<string | null>(null)

  useEffect(() => {
    if (!chat.activeSession) {
      autoEvidenceRef.current = null
      setEvidenceMessageId(null)
      setSelectedSourceKey(null)
      return
    }
    const latestId = latestEvidenceMessage?.id ?? null
    if (latestId && latestId !== autoEvidenceRef.current) {
      autoEvidenceRef.current = latestId
      setEvidenceMessageId(latestId)
      setSelectedSourceKey(null)
    } else if (!latestId) {
      setEvidenceMessageId(null)
      setSelectedSourceKey(null)
      autoEvidenceRef.current = null
    }
  }, [chat.activeSession, latestEvidenceMessage?.id])

  const activeEvidenceMessage = useMemo(() => {
    const selected = messages.find((message) => message.id === evidenceMessageId)
    if (selected && (selected.sources?.length ?? 0) > 0) return selected
    return latestEvidenceMessage ?? null
  }, [evidenceMessageId, latestEvidenceMessage, messages])

  const { items: evidenceItems, isLoading: evidenceLoading } = useEvidence(
    activeEvidenceMessage?.sources,
    backend,
  )

  const effectiveSourceKey = useMemo(() => {
    const sources = activeEvidenceMessage?.sources ?? []
    if (selectedSourceKey && sources.some((source, index) => evidenceKey(source, index) === selectedSourceKey)) {
      return selectedSourceKey
    }
    return sources.length > 0 ? evidenceKey(sources[0], 0) : null
  }, [activeEvidenceMessage, selectedSourceKey])

  if (!user) return null

  const openKnowledge = (
    documentId?: string,
    section: 'knowledge' | 'maintenance' = 'knowledge',
  ) => {
    setKnowledgeDocumentId(documentId ?? null)
    setKnowledgeOpen(true)
    setActiveSection(section)
  }

  const closeKnowledge = () => {
    setKnowledgeOpen(false)
    setKnowledgeDocumentId(null)
    setActiveSection('chat')
  }

  const openAdmin = (tab: AdminTab) => {
    if (!canViewAdmin(user.role)) return
    setAdminTab(tab)
    setAdminOpen(true)
    setActiveSection(tab)
  }

  const closeAdmin = () => {
    setAdminOpen(false)
    setActiveSection('chat')
  }

  const handleNavigate = (section: WorkspaceSection) => {
    setNavOpen(false)
    if (section === 'chat') {
      setActiveSection('chat')
      setHistoryOpen(false)
      setAdminOpen(false)
      setKnowledgeOpen(false)
      return
    }
    if (section === 'knowledge') {
      openKnowledge()
      return
    }
    if (section === 'maintenance') {
      openKnowledge(undefined, 'maintenance')
      return
    }
    if (section === 'history') {
      setActiveSection('history')
      setHistoryOpen(true)
      return
    }
    if (section === 'audit' || section === 'system' || section === 'users') {
      openAdmin(section)
    }
  }

  const handleRoleChange = (role: Role) => {
    changeDemoRole(role)
    setDeleteTarget(null)
    setAdminOpen(false)
    setActiveSection('chat')
    setKnowledgeDocumentId(null)
  }

  const handleCitationClick = (messageId: string, sourceIndex: number) => {
    const message = messages.find((item) => item.id === messageId)
    const source = message?.sources?.[sourceIndex]
    if (!source) return
    setEvidenceMessageId(messageId)
    setSelectedSourceKey(evidenceKey(source, sourceIndex))
    if (!isWide) setEvidenceOpen(true)
  }

  const handleOpenEvidence = (messageId: string) => {
    setEvidenceMessageId(messageId)
    setSelectedSourceKey(null)
    if (!isWide) setEvidenceOpen(true)
  }

  const handleNewChat = () => {
    chat.newChat()
    setEvidenceMessageId(null)
    setSelectedSourceKey(null)
    setEvidenceOpen(false)
    setActiveSection('chat')
  }

  const sourceCount = activeEvidenceMessage?.sources?.length ?? 0
  const headerSubtitle = chat.activeSession
    ? chat.activeSession.title
    : '运营 SOP、制度与培训规范查询'
  const conversationId = chat.activeSession?.conversationId ?? null

  const sidebar = (
    <Sidebar
      active={activeSection}
      user={user}
      mode={backend.mode}
      sessionCount={chat.sessions.length}
      latestSessionAt={chat.sessions[0]?.updatedAt ?? null}
      onNavigate={handleNavigate}
      onChangeRole={handleRoleChange}
      onLogout={logout}
      embedded
    />
  )

  return (
    <div className="flex h-[100dvh] w-full overflow-hidden bg-[#eef1ea] lg:gap-3 lg:p-3">
      <aside className="hidden h-full w-[248px] shrink-0 overflow-hidden rounded-[22px] shadow-soft lg:block">
        <Sidebar
          active={activeSection}
          user={user}
          mode={backend.mode}
          sessionCount={chat.sessions.length}
          latestSessionAt={chat.sessions[0]?.updatedAt ?? null}
          onNavigate={handleNavigate}
          onChangeRole={handleRoleChange}
          onLogout={logout}
        />
      </aside>

      <main className="relative flex min-h-0 min-w-0 flex-1 flex-col overflow-hidden bg-cream lg:rounded-[22px] lg:border lg:border-line/80 lg:shadow-soft">
        <header className="flex h-[62px] shrink-0 items-center gap-2 border-b border-line/80 bg-cream/95 px-3 sm:px-5">
          <button
            type="button"
            onClick={() => setNavOpen(true)}
            aria-label="打开导航"
            className="flex size-9 shrink-0 items-center justify-center rounded-lg border border-line bg-paper text-ink-soft transition-colors hover:border-brand-200 hover:text-ink lg:hidden"
          >
            <Menu className="size-4" />
          </button>

          <div className="min-w-0 flex-1">
            <div className="flex items-center gap-1.5">
              <h1 className="text-[13.5px] font-semibold tracking-tight text-ink">智能问答</h1>
              {backend.mode === 'mock' ? (
                <Badge
                  tone="apricot"
                  className="gap-1 px-1.5 py-0 text-[9px]"
                  title="演示数据，不会调用大模型"
                >
                  <FlaskConical className="size-2.5" />
                  演示模式
                </Badge>
              ) : (
                <Badge tone="green" className="gap-1 px-1.5 py-0 text-[9px]">
                  <PlugZap className="size-2.5" />
                  API 模式
                </Badge>
              )}
            </div>
            <p className="mt-0.5 flex items-center gap-1.5 truncate text-[10px] text-ink-muted">
              <span className="truncate">{headerSubtitle}</span>
              {conversationId && (
                <>
                  <span className="hidden size-0.5 shrink-0 rounded-full bg-line-strong sm:block" />
                  <span className="hidden shrink-0 font-mono text-[9px] sm:inline">
                    会话 {shortId(conversationId, 6)}
                  </span>
                </>
              )}
            </p>
          </div>

          <Button
            variant="outline"
            size="sm"
            className="xl:hidden"
            leftIcon={<PanelRight className="size-3.5" />}
            onClick={() => setEvidenceOpen(true)}
            aria-label={`打开证据面板，当前 ${sourceCount} 条引用`}
          >
            <span className="hidden sm:inline">证据</span>
            <span className="rounded-full bg-brand-50 px-1.5 text-[9.5px] tabular-nums text-brand-600">
              {sourceCount}
            </span>
          </Button>

          <Button
            variant="outline"
            size="sm"
            className="shrink-0"
            leftIcon={<SquarePen className="size-3.5" />}
            onClick={handleNewChat}
          >
            <span className="hidden sm:inline">新对话</span>
            <span className="sm:hidden">新会话</span>
          </Button>
        </header>

        <ChatPanel
          sessionId={chat.activeId}
          messages={messages}
          isSending={chat.isSending}
          mode={backend.mode}
          userName={user.name}
          conversationId={conversationId}
          evidenceMessageId={activeEvidenceMessage?.id ?? null}
          selectedSourceKey={effectiveSourceKey}
          onSend={chat.send}
          onStop={chat.stop}
          onRetry={(messageId) => {
            if (chat.activeId) chat.retry(chat.activeId, messageId)
          }}
          onCitationClick={handleCitationClick}
          onOpenEvidence={handleOpenEvidence}
          onOpenKnowledge={() => openKnowledge()}
        />
      </main>

      <aside className="hidden h-full w-[320px] shrink-0 overflow-hidden rounded-[22px] border border-line/80 bg-[#f3f5f0] shadow-soft xl:block">
        <EvidencePanel
          items={evidenceItems}
          isLoading={evidenceLoading}
          selectedKey={effectiveSourceKey}
          onSelect={setSelectedSourceKey}
          onOpenKnowledge={(documentId) => openKnowledge(documentId)}
        />
      </aside>

      <Drawer
        open={navOpen}
        onClose={() => setNavOpen(false)}
        side="left"
        width="sm"
        title="门店知行"
        subtitle="BranchWise · 门店运营知识助手"
        icon={<BrandMark size={24} />}
        bodyClassName="p-0 overflow-hidden"
      >
        {sidebar}
      </Drawer>

      <Drawer
        open={evidenceOpen}
        onClose={() => setEvidenceOpen(false)}
        width="md"
        title="证据来源"
        subtitle={`当前回答的 ${sourceCount} 条知识库引用`}
        icon={<PanelRight className="size-4" />}
        bodyClassName="p-0 overflow-hidden"
      >
        <EvidencePanel
          items={evidenceItems}
          isLoading={evidenceLoading}
          selectedKey={effectiveSourceKey}
          onSelect={setSelectedSourceKey}
          onOpenKnowledge={(documentId) => {
            setEvidenceOpen(false)
            openKnowledge(documentId)
          }}
          hideHeader
        />
      </Drawer>

      <KnowledgeDrawer
        open={knowledgeOpen}
        onClose={closeKnowledge}
        backend={backend}
        user={user}
        initialDocumentId={knowledgeDocumentId}
        refreshKey={knowledgeRefreshKey}
        onRequestDelete={(document) => setDeleteTarget(document)}
      />

      <HistoryDrawer
        open={historyOpen}
        onClose={() => {
          setHistoryOpen(false)
          setActiveSection('chat')
        }}
        sessions={chat.sessions}
        activeId={chat.activeId}
        onSelect={chat.selectSession}
        onDelete={chat.deleteSession}
        onNew={handleNewChat}
      />

      <AdminDrawer
        open={adminOpen}
        onClose={closeAdmin}
        backend={backend}
        user={user}
        initialTab={adminTab}
        onTabChange={(tab) => setActiveSection(tab)}
      />

      <DeleteDocumentDialog
        open={Boolean(deleteTarget)}
        document={deleteTarget}
        backend={backend}
        onClose={() => setDeleteTarget(null)}
        onExecuted={() => {
          setKnowledgeRefreshKey((key) => key + 1)
        }}
      />
    </div>
  )
}
