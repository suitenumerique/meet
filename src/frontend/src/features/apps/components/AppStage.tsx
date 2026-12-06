import { useLayoutEffect, useRef, useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import {
  RiCloseLine,
  RiExternalLinkLine,
  RiRefreshLine,
} from '@remixicon/react'
import { css } from '@/styled-system/css'
import { Button, LinkButton, Text } from '@/primitives'
import { keys } from '@/api/queryKeys'
import type { ApiApp } from '@/api/useConfig'
import { useSyncAfterDelay } from '@/hooks/useSyncAfterDelay'
import { CONTROL_BAR_REGION_ID } from '@/features/layout/components/ControlBarRegion'
import { getFirstControlBarFocusable } from '@/utils/dom'
import { useAppsApi } from '../api/useAppsApi'

const NOT_RESPONDING_DELAY_MS = 10_000

type AppFrameProps = {
  url?: string
  title: string
  hasLinkFailed: boolean
}

const AppFrame = ({ url, title, hasLinkFailed }: AppFrameProps) => {
  const { t } = useTranslation('rooms', { keyPrefix: 'apps' })
  const [isLoaded, setIsLoaded] = useState(false)
  // The timer runs from mount, so a link request still pending after the delay
  // shows the alert too. The load event fires for the browser's error page as
  // well, when the app's server is down, answers an error or refuses to be
  // framed, so this only covers a server that never answers.
  const isSlow = useSyncAfterDelay(!isLoaded, NOT_RESPONDING_DELAY_MS)

  return (
    <div className={css({ position: 'relative', flexGrow: 1 })}>
      {url && (
        <iframe
          src={url}
          title={title}
          sandbox="allow-scripts allow-same-origin allow-downloads"
          allow="clipboard-read; clipboard-write"
          referrerPolicy="no-referrer"
          onLoad={() => setIsLoaded(true)}
          className={css({
            position: 'absolute',
            inset: 0,
            width: '100%',
            height: '100%',
            border: 'none',
            backgroundColor: 'white',
          })}
        />
      )}
      {(hasLinkFailed || isSlow) && (
        <div
          role="alert"
          className={css({
            position: 'absolute',
            inset: 0,
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'center',
            padding: '1rem',
            backgroundColor: 'primaryDark.50',
            color: 'white',
            textAlign: 'center',
          })}
        >
          {t('notResponding')}
        </div>
      )}
    </div>
  )
}

export const AppStage = ({ app }: { app: ApiApp }) => {
  const { t } = useTranslation('rooms', { keyPrefix: 'apps' })
  const { fetchLink, closeApp } = useAppsApi()
  const [reloadCount, setReloadCount] = useState(0)
  const stageRef = useRef<HTMLDivElement>(null)

  // Leaving unmounts the button that had focus: hand focus to the control bar
  // rather than let it fall to the page body.
  useLayoutEffect(() => {
    const stage = stageRef.current
    return () => {
      if (stage?.contains(document.activeElement)) {
        getFirstControlBarFocusable(CONTROL_BAR_REGION_ID)?.focus()
      }
    }
  }, [])

  const { data, isError, refetch } = useQuery({
    queryKey: [keys.appLink, app.id],
    queryFn: () => fetchLink(app.id),
    // Each meeting has its own link, so an earlier one is never reused.
    gcTime: 0,
    staleTime: Infinity,
    refetchOnWindowFocus: false,
    retry: false,
  })
  const url = data?.url

  const reload = () => {
    setReloadCount((count) => count + 1)
    if (isError) void refetch()
  }

  return (
    <div
      ref={stageRef}
      className={css({
        display: 'flex',
        flexDirection: 'column',
        height: '100%',
        minWidth: 0,
        borderRadius: '8px',
        overflow: 'hidden',
        backgroundColor: 'primaryDark.50',
      })}
    >
      <div
        className={css({
          display: 'flex',
          alignItems: 'center',
          gap: '0.25rem',
          paddingX: '0.75rem',
          paddingY: '0.25rem',
          color: 'white',
        })}
      >
        <Text as="h2" margin={false} className={css({ flexGrow: 1 })}>
          {app.label}
        </Text>
        <LinkButton
          square
          size="sm"
          variant="primaryTextDark"
          aria-label={t('popOut')}
          tooltip={t('popOut')}
          isDisabled={!url}
          href={url}
          target="_blank"
          rel="noopener noreferrer"
        >
          <RiExternalLinkLine />
        </LinkButton>
        <Button
          square
          size="sm"
          variant="primaryTextDark"
          aria-label={t('reload')}
          tooltip={t('reload')}
          onPress={reload}
        >
          <RiRefreshLine />
        </Button>
        <Button
          square
          size="sm"
          variant="primaryTextDark"
          aria-label={t('close')}
          tooltip={t('close')}
          onPress={() => closeApp(app.id)}
        >
          <RiCloseLine />
        </Button>
      </div>
      {/* A new link or a reload mounts a new frame and restarts its timer. */}
      <AppFrame
        key={`${url}-${reloadCount}`}
        url={url}
        title={app.label}
        hasLinkFailed={isError}
      />
    </div>
  )
}
