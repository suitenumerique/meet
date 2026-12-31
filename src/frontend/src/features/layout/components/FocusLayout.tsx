import { ParticipantTile } from '@/features/participantTile/components/ParticipantTile.tsx'
import type { FocusLayoutProps } from '@livekit/components-react'

export function FocusLayout({ trackRef, ...htmlProps }: FocusLayoutProps) {
  // Pinned, a shared screen takes the stage: its name would only cover it.
  return (
    <ParticipantTile trackRef={trackRef} hideScreenShareName {...htmlProps} />
  )
}
