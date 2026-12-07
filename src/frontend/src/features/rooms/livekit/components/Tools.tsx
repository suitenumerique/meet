import { A, Div, Icon, Text } from '@/primitives'
import { css } from '@/styled-system/css'
import { Button as RACButton } from 'react-aria-components'
import { useTranslation } from 'react-i18next'
import { ReactNode, useId } from 'react'
import { SubPanelId, useSidePanel } from '../hooks/useSidePanel'
import { useRestoreFocus } from '@/hooks/useRestoreFocus'
import {
  useIsRecordingModeEnabled,
  RecordingMode,
  TranscriptSidePanel,
  ScreenRecordingSidePanel,
} from '@/features/recording'
import { useConfig } from '@/api/useConfig'
import { useAppsApi } from '@/features/apps/api/useAppsApi'
import { useAppParticipantCounts } from '@/features/apps/hooks/useAppParticipantCounts'
import { AppIcon } from '@/features/apps/components/AppIcon'
import { useLocalApp } from '@/features/apps/hooks/useLocalApp'
import { clearPinnedTrack, closeSidePanel } from '@/stores/layout'

export interface ToolsButtonProps {
  icon: ReactNode
  title: string
  description: string
  onPress: () => void
  // How many people use the tool now.
  count?: number
  // Set while others use the tool and this participant could join them.
  highlighted?: boolean
}

const ToolButton = ({
  icon,
  title,
  description,
  onPress,
  count = 0,
  highlighted = false,
}: ToolsButtonProps) => {
  const descriptionId = useId()
  return (
    <RACButton
      aria-label={title}
      aria-describedby={descriptionId}
      data-highlighted={highlighted || undefined}
      className={css({
        display: 'flex',
        flexDirection: 'row',
        alignItems: 'center',
        justifyContent: 'start',
        paddingY: '0.5rem',
        paddingX: '0.75rem 1.5rem',
        borderRadius: '30px',
        width: 'full',
        backgroundColor: 'gray.50',
        textAlign: 'start',
        '&[data-hovered]': {
          backgroundColor: 'primary.50',
          cursor: 'pointer',
        },
        // The primaryDark selected look, without a pressed state: joining is
        // a one-shot action.
        '&[data-highlighted]': {
          backgroundColor: 'primaryDark.700',
          color: 'primaryDark.100',
          '& p': {
            color: 'inherit',
          },
        },
      })}
      onPress={onPress}
    >
      <div
        className={css({
          height: '40px',
          minWidth: '40px',
          borderRadius: '25px',
          marginRight: '0.75rem',
          display: 'flex',
          justifyContent: 'center',
          alignItems: 'center',
          position: 'relative',
          background: 'primary.800',
          color: 'white',
        })}
      >
        {icon}
      </div>
      <div>
        <Text
          margin={false}
          as="h2"
          className={css({
            display: 'flex',
            gap: 0.25,
            fontWeight: 'semibold',
          })}
          aria-hidden="true"
        >
          {title}
        </Text>
        <Text as="p" variant="smNote" wrap="pretty" id={descriptionId}>
          {description}
        </Text>
      </div>
      <div
        className={css({
          marginLeft: 'auto',
          height: '100%',
          display: 'flex',
          justifyContent: 'center',
          alignItems: 'center',
          gap: '0.25rem',
          fontWeight: 'semibold',
        })}
      >
        {count > 0 && <span aria-hidden="true">{count}</span>}
        <Icon name="chevron_forward" />
      </div>
    </RACButton>
  )
}

export const Tools = () => {
  const { data } = useConfig()
  const {
    openTranscript,
    openScreenRecording,
    activeSubPanelId,
    isToolsOpen,
    isSidePanelOpen,
  } = useSidePanel()
  const { t } = useTranslation('rooms', { keyPrefix: 'moreTools' })
  const { openApp } = useAppsApi()
  const appCounts = useAppParticipantCounts()
  const localApp = useLocalApp()

  // Restore focus to the element that opened the Tools panel
  // following the same pattern as Chat.
  useRestoreFocus(isToolsOpen, {
    // If the active element is a MenuItem (DIV) that will be unmounted when the menu closes,
    // find the "more options" button ("Plus d'options") that opened the menu
    resolveTrigger: (activeEl) => {
      if (activeEl?.tagName === 'DIV') {
        return document.querySelector<HTMLElement>('#room-options-trigger')
      }
      // For direct button clicks (e.g. "Plus d'outils"), use the active element as is
      return activeEl
    },
    restoreFocusRaf: true,
    preventScroll: true,
    shouldRestoreOnClose: () => !isSidePanelOpen,
  })

  const isTranscriptEnabled = useIsRecordingModeEnabled(
    RecordingMode.Transcript
  )

  const isScreenRecordingEnabled = useIsRecordingModeEnabled(
    RecordingMode.ScreenRecording
  )

  switch (activeSubPanelId) {
    case SubPanelId.TRANSCRIPT:
      return <TranscriptSidePanel />
    case SubPanelId.SCREEN_RECORDING:
      return <ScreenRecordingSidePanel />
    default:
      break
  }

  return (
    <Div
      display="flex"
      overflowY="scroll"
      padding="0 0.75rem"
      flexGrow={1}
      flexDirection="column"
      alignItems="start"
      gap={0.5}
    >
      <Text
        variant="note"
        wrap="balance"
        className={css({
          textStyle: 'sm',
          paddingX: '0.75rem',
          paddingTop: '0.25rem',
          marginBottom: '1rem',
        })}
      >
        {t('body')}{' '}
        {data?.support?.help_article_more_tools && (
          <A
            href={data.support.help_article_more_tools}
            target="_blank"
            rel="noopener noreferrer"
            externalIcon
            color="note"
            aria-label={t('linkAriaLabel')}
          >
            {t('moreLink')}
          </A>
        )}
      </Text>
      {/* eslint-disable-next-line jsx-a11y/no-redundant-roles */}
      <ul
        role="list"
        className={css({
          display: 'flex',
          flexDirection: 'column',
          gap: 0.5,
          width: 'full',
        })}
      >
        {isTranscriptEnabled && (
          <li>
            <ToolButton
              icon={<Icon name="speech_to_text" />}
              title={t('tools.transcript.title')}
              description={t('tools.transcript.body')}
              onPress={() => openTranscript()}
            />
          </li>
        )}
        {isScreenRecordingEnabled && (
          <li>
            <ToolButton
              icon={<Icon name="mode_standby" />}
              title={t('tools.screenRecording.title')}
              description={t('tools.screenRecording.body')}
              onPress={() => openScreenRecording()}
            />
          </li>
        )}
        {data?.apps?.map((app) => {
          const count = appCounts.get(app.id)
          // The count is of the others: no invitation to the app this
          // participant already has open.
          const isLocal = app.id === localApp?.id
          return (
            <li key={app.id}>
              <ToolButton
                icon={<AppIcon name={app.icon} />}
                title={app.label}
                count={count}
                highlighted={!!count && !isLocal}
                description={
                  isLocal
                    ? t('tools.app.open')
                    : count
                      ? t('tools.app.inUse', { count })
                      : t('tools.app.body')
                }
                onPress={async () => {
                  // The panel would stay over the app, so it closes once the
                  // app opens; a failed open keeps it, and says so. The app
                  // already open is only hidden by a pin: lift the pin.
                  if (isLocal) clearPinnedTrack()
                  else if (!(await openApp(app.id))) return
                  closeSidePanel()
                }}
              />
            </li>
          )
        })}
      </ul>
    </Div>
  )
}
