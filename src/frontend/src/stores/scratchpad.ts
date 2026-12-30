import { proxy, ref } from 'valtio'
import * as Y from 'yjs'
import { Awareness } from 'y-protocols/awareness'
import type { LiveKitYjsProvider } from '@/features/scratchpad/livekitYjsProvider'

export type ScratchpadCollaborator = {
  clientId: number
  identity: string
  name: string
  color: string
  isLocal: boolean
  hasActiveCursor: boolean
}

type RefBox<T extends object> = ReturnType<typeof ref<T>>

type ScratchpadState = {
  doc: RefBox<Y.Doc> | null
  yText: RefBox<Y.Text> | null
  awareness: RefBox<Awareness> | null
  undoManager: RefBox<Y.UndoManager> | null
  provider: RefBox<LiveKitYjsProvider> | null
  hasUnreadChanges: boolean
  isReadOnly: boolean
  collaborators: ScratchpadCollaborator[]
}

export const scratchpadStore = proxy<ScratchpadState>({
  doc: null,
  yText: null,
  awareness: null,
  undoManager: null,
  provider: null,
  hasUnreadChanges: false,
  isReadOnly: false,
  collaborators: [],
})

export const initScratchpadSession = (session: {
  doc: Y.Doc
  yText: Y.Text
  awareness: Awareness
  undoManager: Y.UndoManager
  provider: LiveKitYjsProvider
  isReadOnly: boolean
}): void => {
  scratchpadStore.doc = ref(session.doc)
  scratchpadStore.yText = ref(session.yText)
  scratchpadStore.awareness = ref(session.awareness)
  scratchpadStore.undoManager = ref(session.undoManager)
  scratchpadStore.provider = ref(session.provider)
  scratchpadStore.hasUnreadChanges = false
  scratchpadStore.isReadOnly = session.isReadOnly
  scratchpadStore.collaborators = []
}

export const resetScratchpadStore = (): void => {
  scratchpadStore.doc = null
  scratchpadStore.yText = null
  scratchpadStore.awareness = null
  scratchpadStore.undoManager = null
  scratchpadStore.provider = null
  scratchpadStore.hasUnreadChanges = false
  scratchpadStore.isReadOnly = false
  scratchpadStore.collaborators = []
}

export const markScratchpadRead = (): void => {
  scratchpadStore.hasUnreadChanges = false
}
