import { css, cx } from '@/styled-system/css'
import React from 'react'
import {
  AudioTrack,
  ParticipantTileProps,
  useEnsureTrackRef,
  useFeatureContext,
  useMaybeTrackRefContext,
  useParticipantTile,
  VideoTrack,
  TrackRefContext,
  ParticipantContextIfNeeded,
  useParticipantInfo,
} from '@livekit/components-react'
import {
  isEqualTrackRef,
  isTrackReference,
  TrackReferenceOrPlaceholder,
} from '@livekit/components-core'
import { Track } from 'livekit-client'
import { ParticipantPlaceholder } from './ParticipantPlaceholder'
import { ParticipantTileFocus } from './participantTileFocus/ParticipantTileFocus'
import { FullScreenShareWarning } from './FullScreenShareWarning'
import { ScreenShareZoomableVideo } from '@/features/rooms/livekit/components/ScreenShareZoomableVideo'
import { useTranslation } from 'react-i18next'
import { getShortcutDescriptorById } from '@/features/shortcuts/catalog'
import { formatShortcutLabel } from '@/features/shortcuts/formatLabels'
import { KeyboardShortcutHint } from './KeyboardShortcutHint'
import { layoutStore, clearPinnedTrack } from '@/stores/layout'
import { ParticipantMetadata } from './ParticipantMetadata'
import { getParticipantColor } from '@/features/rooms/utils/getParticipantColor'

export function TrackRefContextIfNeeded(
  props: React.PropsWithChildren<{
    trackRef?: TrackReferenceOrPlaceholder
  }>
) {
  const hasContext = !!useMaybeTrackRefContext()
  return props.trackRef && !hasContext ? (
    <TrackRefContext.Provider value={props.trackRef}>
      {props.children}
    </TrackRefContext.Provider>
  ) : (
    <>{props.children}</>
  )
}

interface ParticipantTileExtendedProps extends ParticipantTileProps {
  disableMetadata?: boolean
  disableTileControls?: boolean
  /** Leaves the name of a shared screen out, the rest of the tile as is. */
  hideScreenShareName?: boolean
}

/**
 * Ring around the tile of a participant who is speaking, in place of the one
 * LiveKit draws inside the tile.
 *
 * It is a shadow, next to the one of `livekit.css`, which it has to win
 * over: the outline stays free for the focus ring of the tile, which is
 * focusable.
 */
const speakingRing = css({
  '&::after': {
    display: 'none!',
  },
  boxShadow: '0 0 0 3px transparent, var(--lk-box-shadow)!',
  transition: 'box-shadow 400ms 500ms',
  '&[data-lk-speaking=true]:not([data-lk-source=screen_share])': {
    boxShadow: '0 0 0 3px {colors.brand.350}, var(--lk-box-shadow)!',
    transition: 'box-shadow 200ms',
  },
  // The tile is a div: the focus rings of index.css leave it out, and its
  // reset to a transparent outline has to be beaten. Out of the speaking ring.
  '&:focus-visible': {
    outline: '2px solid {colors.focusRing}!',
    outlineOffset: '3px',
  },
  '.lk-carousel &': {
    '&, &:not(#_):not(#_)': {
      boxShadow: 'var(--lk-box-shadow)!',
    },
    // the carousel clips what goes past its tiles
    '&:focus-visible': {
      outlineOffset: '-2px',
    },
    '&::after': {
      display: 'block!',
      border: '3px solid transparent!',
      transition: 'border-color 400ms 500ms!',
    },
    '&[data-lk-speaking=true]:not([data-lk-source=screen_share])::after': {
      borderColor: 'brand.350!',
      transition: 'border-color 200ms!',
    },
  },
  _motionReduce: {
    transition: 'none',
  },
})

export const ParticipantTile: (
  props: ParticipantTileExtendedProps & React.RefAttributes<HTMLDivElement>
) => React.ReactNode = /* @__PURE__ */ React.forwardRef<
  HTMLDivElement,
  ParticipantTileExtendedProps
>(function ParticipantTile(
  {
    trackRef,
    children,
    onParticipantClick,
    disableSpeakingIndicator,
    disableMetadata,
    disableTileControls,
    hideScreenShareName,
    ...htmlProps
  }: ParticipantTileExtendedProps,
  ref
) {
  const trackReference = useEnsureTrackRef(trackRef)
  const { elementProps } = useParticipantTile<HTMLDivElement>({
    htmlProps,
    disableSpeakingIndicator,
    onParticipantClick,
    trackRef: trackReference,
  })
  const autoManageSubscription = useFeatureContext()?.autoSubscription

  const handleSubscribe = React.useCallback(
    (subscribed: boolean) => {
      if (
        trackReference.source &&
        !subscribed &&
        layoutStore.pinnedTrackRef &&
        isEqualTrackRef(trackReference, layoutStore.pinnedTrackRef)
      ) {
        clearPinnedTrack()
      }
    },
    [trackReference]
  )

  const isScreenShare = trackReference.source != Track.Source.Camera
  const isRemoteScreenShare =
    isScreenShare && !trackReference.participant.isLocal
  const [hasKeyboardFocus, setHasKeyboardFocus] = React.useState(false)

  const participantColor = getParticipantColor(trackReference.participant)

  const { identity, name } = useParticipantInfo({
    participant: trackReference.participant,
  })
  const participantName = name || identity || 'Unknown'

  // tileRef: fullscreen target, and the node the focus overlay listens on.
  // setRefs merges it with the forwarded ref on the same node.
  const tileRef = React.useRef<HTMLDivElement>(null)
  const setRefs = React.useCallback(
    (node: HTMLDivElement | null) => {
      ;(tileRef as React.MutableRefObject<HTMLDivElement | null>).current = node
      if (typeof ref === 'function') ref(node)
      else if (ref)
        (ref as React.MutableRefObject<HTMLDivElement | null>).current = node
    },
    [ref]
  )

  const { t } = useTranslation('rooms', { keyPrefix: 'participantTileFocus' })

  const interactiveProps = {
    ...elementProps,
    className: cx(elementProps.className, speakingRing),
    tabIndex: 0,
    'aria-label': t('containerLabel', { name: participantName }),
    onFocus: (event: React.FocusEvent<HTMLDivElement>) => {
      elementProps.onFocus?.(event)
      const target = event.target as HTMLElement | null
      const isFocusVisible = !!target?.matches?.(':focus-visible')
      setHasKeyboardFocus(isFocusVisible)
    },
    onBlur: (event: React.FocusEvent<HTMLDivElement>) => {
      elementProps.onBlur?.(event)
      const nextTarget = event.relatedTarget as Node | null
      if (!event.currentTarget.contains(nextTarget)) {
        setHasKeyboardFocus(false)
      }
    },
  }

  const isVideoTrack =
    isTrackReference(trackReference) &&
    trackReference.publication.kind === 'video'

  let trackMedia: React.ReactNode = null
  if (isVideoTrack) {
    const videoTrack = (
      <VideoTrack
        trackRef={trackReference}
        onSubscriptionStatusChanged={handleSubscribe}
        manageSubscription={autoManageSubscription}
      />
    )
    // Zoom toolbar stays out of picture-in-picture: that window has its own
    // document and the fullscreen API is off. Follow-up PR can restore zoom
    // there without the dead fullscreen button.
    trackMedia =
      isRemoteScreenShare && !disableTileControls ? (
        <ScreenShareZoomableVideo tileRef={tileRef}>
          {videoTrack}
        </ScreenShareZoomableVideo>
      ) : (
        videoTrack
      )
  } else if (isTrackReference(trackReference)) {
    trackMedia = (
      <AudioTrack
        trackRef={trackReference}
        onSubscriptionStatusChanged={handleSubscribe}
      />
    )
  }

  return (
    <div ref={setRefs} style={{ position: 'relative' }} {...interactiveProps}>
      <TrackRefContextIfNeeded trackRef={trackReference}>
        <ParticipantContextIfNeeded participant={trackReference.participant}>
          {trackReference.participant.isLocal && (
            <FullScreenShareWarning trackReference={trackReference} />
          )}
          {children ?? (
            <>
              {trackMedia}
              <div className="lk-participant-placeholder">
                <ParticipantPlaceholder
                  color={participantColor}
                  displayedNamed={participantName}
                />
              </div>
              {!disableMetadata && !(hideScreenShareName && isScreenShare) && (
                <ParticipantMetadata
                  displayedName={participantName}
                  isScreenShare={isScreenShare}
                  participant={trackReference.participant}
                />
              )}
            </>
          )}
          {!disableMetadata && !disableTileControls && (
            <ParticipantTileFocus
              trackRef={trackReference}
              tileRef={tileRef}
              hasKeyboardFocus={hasKeyboardFocus}
            />
          )}
        </ParticipantContextIfNeeded>
      </TrackRefContextIfNeeded>
      <KeyboardShortcutHint
        hint={t('toolbarHint', {
          shortcut: formatShortcutLabel(
            getShortcutDescriptorById('open-shortcuts')?.shortcut
          ),
        })}
      />
    </div>
  )
})
