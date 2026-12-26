import { useEffect } from 'react'
import * as Y from 'yjs'
import { Awareness } from 'y-protocols/awareness'
import { useRoomContext } from '@livekit/components-react'
import { Participant, RoomEvent } from 'livekit-client'
import { getParticipantColor } from '@/features/rooms/utils/getParticipantColor'
import {
  PanelId,
  useSidePanel,
} from '@/features/rooms/livekit/hooks/useSidePanel'
import { layoutStore } from '@/stores/layout'
import {
  initScratchpadSession,
  markScratchpadRead,
  resetScratchpadStore,
  scratchpadStore,
  type ScratchpadCollaborator,
} from '@/stores/scratchpad'
import {
  buildColorLight,
  LiveKitYjsProvider,
  type ScratchpadUser,
} from '../livekitYjsProvider'

const buildLocalUser = (participant: Participant): ScratchpadUser => {
  const color = getParticipantColor(participant)
  return {
    identity: participant.identity,
    name: participant.name || participant.identity || 'Anonymous',
    color,
    colorLight: buildColorLight(color),
  }
}

const collectCollaborators = (
  awareness: Awareness,
  localClientId: number
): ScratchpadCollaborator[] => {
  const byIdentity = new Map<string, ScratchpadCollaborator>()

  awareness.getStates().forEach((state, clientId) => {
    const user = state?.user as Partial<ScratchpadUser> | undefined
    if (!user?.name) return
    const identity = user.identity || String(clientId)
    const isLocal = clientId === localClientId
    const hasActiveCursor = state?.cursor != null

    const existing = byIdentity.get(identity)
    if (
      !existing ||
      isLocal ||
      (hasActiveCursor && !existing.hasActiveCursor)
    ) {
      byIdentity.set(identity, {
        clientId,
        identity,
        name: user.name,
        color: user.color || 'rgb(87, 44, 216)',
        isLocal,
        hasActiveCursor,
      })
    }
  })

  return Array.from(byIdentity.values()).sort((a, b) => {
    if (a.hasActiveCursor !== b.hasActiveCursor) {
      return a.hasActiveCursor ? -1 : 1
    }
    if (a.isLocal !== b.isLocal) return a.isLocal ? -1 : 1
    return a.name.localeCompare(b.name)
  })
}

// Headless room-level provider — keeps the Yjs document in sync even while the
// scratchpad side panel is closed.
export const ScratchpadProvider = () => {
  const room = useRoomContext()
  const { isScratchpadOpen } = useSidePanel()

  useEffect(() => {
    if (isScratchpadOpen) {
      markScratchpadRead()
    }
  }, [isScratchpadOpen])

  useEffect(() => {
    const doc = new Y.Doc()
    const yText = doc.getText('scratchpad')
    const awareness = new Awareness(doc)
    const undoManager = new Y.UndoManager(yText)

    const provider = new LiveKitYjsProvider({
      room,
      doc,
      awareness,
      onRemoteDocUpdate: () => {
        if (layoutStore.activePanelId !== PanelId.SCRATCHPAD) {
          scratchpadStore.hasUnreadChanges = true
        }
      },
    })

    const syncLocalUser = () => {
      if (!room.localParticipant) return
      provider.setLocalUser(buildLocalUser(room.localParticipant))
    }

    const syncPermissions = () => {
      scratchpadStore.isReadOnly = !provider.canPublishData()
    }

    const syncCollaborators = () => {
      scratchpadStore.collaborators = collectCollaborators(
        awareness,
        doc.clientID
      )
    }

    initScratchpadSession({
      doc,
      yText,
      awareness,
      undoManager,
      provider,
      isReadOnly: !provider.canPublishData(),
    })

    syncLocalUser()
    syncCollaborators()

    awareness.on('change', syncCollaborators)

    const handleNameChanged = (_name: string, participant: Participant) => {
      if (participant.isLocal) syncLocalUser()
    }
    const handleAttributesChanged = (
      _changed: Record<string, string>,
      participant: Participant
    ) => {
      if (participant.isLocal) syncLocalUser()
    }
    const handlePermissionsChanged = (
      _prev: unknown,
      participant: Participant
    ) => {
      if (participant.isLocal) syncPermissions()
    }
    const handleConnected = () => {
      syncLocalUser()
      syncPermissions()
    }

    room.on(RoomEvent.ParticipantNameChanged, handleNameChanged)
    room.on(RoomEvent.ParticipantAttributesChanged, handleAttributesChanged)
    room.on(RoomEvent.ParticipantPermissionsChanged, handlePermissionsChanged)
    room.on(RoomEvent.Connected, handleConnected)

    return () => {
      awareness.off('change', syncCollaborators)
      room.off(RoomEvent.ParticipantNameChanged, handleNameChanged)
      room.off(RoomEvent.ParticipantAttributesChanged, handleAttributesChanged)
      room.off(
        RoomEvent.ParticipantPermissionsChanged,
        handlePermissionsChanged
      )
      room.off(RoomEvent.Connected, handleConnected)

      provider.destroy()
      undoManager.destroy()
      awareness.destroy()
      doc.destroy()
      resetScratchpadStore()
    }
  }, [room])

  return null
}
