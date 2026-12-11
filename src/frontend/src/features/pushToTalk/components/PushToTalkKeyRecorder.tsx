import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useSnapshot } from 'valtio'
import { Button, Text } from '@/primitives'
import { css } from '@/styled-system/css'
import {
  DEFAULT_PUSH_TO_TALK_KEY_CODE,
  pushToTalkStore,
  resetPushToTalkKeyCode,
  setPushToTalkKeyCode,
  setPushToTalkRecordingKey,
} from '@/stores/pushToTalk'
import { formatPushToTalkKeyLabel, isValidPushToTalkKeyCode } from '../utils'

const containerStyle = css({
  display: 'flex',
  flexDirection: 'column',
  gap: '0.4rem',
})

const controlsRowStyle = css({
  display: 'flex',
  alignItems: 'center',
  flexWrap: 'wrap',
  gap: '0.5rem',
})

const keyBadgeStyle = css({
  display: 'inline-flex',
  alignItems: 'center',
  justifyContent: 'center',
  minWidth: '4.5rem',
  padding: '0.35rem 0.65rem',
  borderRadius: '6px',
  border: '1px solid',
  borderColor: 'greyscale.300',
  backgroundColor: 'greyscale.100',
  color: 'greyscale.900',
  fontFamily: 'monospace',
  fontSize: '0.875rem',
  fontWeight: 600,
  whiteSpace: 'nowrap',
})

const recordingBadgeStyle = css({
  borderColor: 'primary.600',
  backgroundColor: 'primary.100',
  color: 'primary.900',
})

export const PushToTalkKeyRecorder = () => {
  const { t } = useTranslation('settings', { keyPrefix: 'audio.pushToTalk' })
  const { keyCode } = useSnapshot(pushToTalkStore)
  const [isListening, setIsListening] = useState(false)
  const [invalidKeyFeedback, setInvalidKeyFeedback] = useState(false)

  useEffect(() => {
    setPushToTalkRecordingKey(isListening)
    if (!isListening) return

    const handleKeyDown = (event: KeyboardEvent) => {
      event.preventDefault()
      event.stopPropagation()

      if (event.code === 'Escape') {
        setIsListening(false)
        setInvalidKeyFeedback(false)
        return
      }

      if (!isValidPushToTalkKeyCode(event.code)) {
        setInvalidKeyFeedback(true)
        return
      }

      setPushToTalkKeyCode(event.code)
      setInvalidKeyFeedback(false)
      setIsListening(false)
    }

    const handleBlur = () => {
      setIsListening(false)
    }

    window.addEventListener('keydown', handleKeyDown, true)
    window.addEventListener('blur', handleBlur)

    return () => {
      window.removeEventListener('keydown', handleKeyDown, true)
      window.removeEventListener('blur', handleBlur)
      setPushToTalkRecordingKey(false)
    }
  }, [isListening])

  const keyLabel = formatPushToTalkKeyLabel(keyCode)
  const isCustomKey = keyCode !== DEFAULT_PUSH_TO_TALK_KEY_CODE

  return (
    <div className={containerStyle}>
      <Text variant="sm">{t('shortcut.label')}</Text>
      <div className={controlsRowStyle}>
        <kbd
          className={
            isListening
              ? `${keyBadgeStyle} ${recordingBadgeStyle}`
              : keyBadgeStyle
          }
          aria-live="polite"
        >
          {isListening ? t('shortcut.listening') : keyLabel}
        </kbd>
        <Button
          size="sm"
          variant={isListening ? 'secondary' : 'tertiary'}
          onPress={() => {
            setInvalidKeyFeedback(false)
            setIsListening((prev) => !prev)
          }}
        >
          {isListening ? t('shortcut.cancel') : t('shortcut.change')}
        </Button>
        {isCustomKey && !isListening && (
          <Button
            size="sm"
            variant="quaternaryText"
            onPress={() => {
              setInvalidKeyFeedback(false)
              resetPushToTalkKeyCode()
            }}
          >
            {t('shortcut.reset')}
          </Button>
        )}
      </div>
      <Text variant="smNote">
        {invalidKeyFeedback
          ? t('shortcut.invalidKey')
          : isListening
            ? t('shortcut.listeningHint')
            : t('shortcut.description')}
      </Text>
    </div>
  )
}
