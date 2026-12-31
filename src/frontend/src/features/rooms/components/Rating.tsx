import { Button, H, Text, TextArea } from '@/primitives'
import { useEffect, useId, useMemo, useState } from 'react'
import { css, cva } from '@/styled-system/css'
import { useTranslation } from 'react-i18next'
import { styled, VStack } from '@/styled-system/jsx'
import {
  RadioButton as RACRadioButton,
  RadioField as RACRadioField,
  RadioGroup as RACRadioGroup,
} from 'react-aria-components'
import { useIsAnalyticsEnabled } from '@/features/analytics/hooks/useIsAnalyticsEnabled'
import { captureEvent } from '@/features/analytics/telemetry'
import { RiCheckLine } from '@remixicon/react'
import { useScreenReaderAnnounce } from '@/hooks/useScreenReaderAnnounce'

const Card = styled('div', {
  base: {
    border: '1px solid',
    borderColor: 'border.surface.primary',
    backgroundColor: 'background.surface.primary',
    padding: '1rem',
    marginTop: '1.5rem',
    borderRadius: '4px',
    width: '100%',
    maxWidth: '410px',
    minHeight: '196px',
  },
})

// The ratings share the border of a field of the UI kit.
const Bar = styled(RACRadioGroup, {
  base: {
    display: 'flex',
    border: '1px solid',
    borderColor: 'border.semantic.neutral.tertiary',
    borderRadius: '4px',
    overflow: 'hidden',
  },
})

// The field only takes its share of the bar, the button inside draws the option
const ratingFieldClass = css({
  display: 'flex',
  flexGrow: '1',
  flexBasis: 0,
  minWidth: 0,
})

const ratingButtonRecipe = cva({
  base: {
    // anchor the visually hidden input, so it scrolls with the radio
    position: 'relative',
    flexGrow: '1',
    backgroundColor: 'background.surface.primary',
    color: 'content.semantic.neutral.primary',
    fontWeight: 'medium',
    border: 'none',
    borderRadius: 0,
    padding: { base: '0.5rem 0.25rem', xsm: '0.5rem 0.85rem' },
    display: 'flex',
    alignItems: 'center',
    justifyContent: 'center',
    gap: '0.25rem',
    textAlign: 'center',
    cursor: 'pointer',
    transition: 'background-color 150ms',
    // Inset, so the Bar's overflow does not clip the focus ring
    '&[data-focus-visible]': {
      outline: '2px solid!',
      outlineColor: 'focusRing!',
      outlineOffset: '-2px!',
    },
  },
  variants: {
    selected: {
      true: {
        backgroundColor: 'background.semantic.brand.primary',
        color: 'content.semantic.brand.on-brand',
        '&[data-hovered]': {
          backgroundColor: 'background.semantic.brand.primary-hover',
        },
      },
      false: {
        '&[data-hovered]': {
          backgroundColor: 'background.semantic.neutral.tertiary',
        },
      },
    },
    borderLeft: {
      true: {
        borderLeft: '1px solid {colors.border.semantic.neutral.tertiary}',
      },
    },
  },
})

const labelRecipe = cva({
  base: {
    color: 'content.semantic.neutral.secondary',
    paddingTop: '0.25rem',
  },
})

const useFocusOnMount = (id: string, moveFocus: boolean) => {
  useEffect(() => {
    if (moveFocus) document.getElementById(id)?.focus()
  }, [id, moveFocus])
}

const TEXT_AREA_ID = 'feedbackInput'

const OpenFeedback = ({
  onNext,
  metadata,
  moveFocus = false,
}: {
  onNext: () => void
  metadata?: Record<string, unknown>
  moveFocus?: boolean
}) => {
  const { t } = useTranslation('rooms', { keyPrefix: 'openFeedback' })
  const [feedback, setFeedback] = useState('')
  const questionId = useId()
  const optionalId = useId()
  useFocusOnMount(TEXT_AREA_ID, moveFocus)

  const onContinue = () => {
    setFeedback('')
    onNext()
  }

  const onSubmit = () => {
    try {
      captureEvent('open-feedback', {
        feedback,
        ...metadata,
      })
    } catch (e) {
      console.warn(e)
    } finally {
      onContinue()
    }
  }

  return (
    <Card>
      <H lvl={3} centered id={questionId}>
        {t('question')}
      </H>
      <span id={optionalId} className="sr-only">
        {t('placeholder')} - {t('optional')}
      </span>
      <TextArea
        id={TEXT_AREA_ID}
        aria-labelledby={questionId}
        aria-describedby={optionalId}
        name="feedback"
        placeholder={t('placeholder')}
        css={{
          _placeholder: { color: 'content.semantic.neutral.secondary' },
        }}
        value={feedback}
        onChange={(e) => setFeedback(e.target.value)}
        style={{
          minHeight: '150px',
          marginBottom: '1rem',
        }}
      />
      <VStack gap="xs">
        <Button
          variant="primary"
          size="sm"
          fullWidth
          isDisabled={!feedback}
          onPress={onSubmit}
        >
          {t('submit')}
        </Button>
        <Button
          invisible
          variant="secondary"
          size="sm"
          fullWidth
          onPress={onNext}
        >
          {t('skip')}
        </Button>
      </VStack>
    </Card>
  )
}

const RateQuality = ({
  onNext,
  metadata,
  maxRating = 5,
  moveFocus = false,
}: {
  onNext: () => void
  metadata?: Record<string, unknown>
  maxRating?: number
  moveFocus?: boolean
}) => {
  const { t } = useTranslation('rooms', { keyPrefix: 'rating' })
  const [selectedRating, setSelectedRating] = useState<number | null>(null)
  const questionId = useId()
  const minLabelId = useId()
  const maxLabelId = useId()
  useFocusOnMount(questionId, moveFocus)

  const onSubmit = () => {
    try {
      captureEvent('quality-rating', {
        rating: selectedRating,
        ...metadata,
      })
    } catch (e) {
      console.warn(e)
    } finally {
      setSelectedRating(null)
      onNext()
    }
  }

  return (
    <Card>
      <H lvl={3} centered id={questionId} tabIndex={-1}>
        {t('question')}
      </H>
      <Bar
        aria-labelledby={questionId}
        orientation="horizontal"
        value={selectedRating?.toString() ?? null}
        onChange={(value) => setSelectedRating(Number(value))}
      >
        {[...Array(maxRating)].map((_, index) => (
          <RACRadioField
            key={index}
            value={String(index + 1)}
            aria-label={t('option', { value: index + 1, max: maxRating })}
            aria-describedby={
              index === 0
                ? minLabelId
                : index === maxRating - 1
                  ? maxLabelId
                  : undefined
            }
            className={ratingFieldClass}
          >
            <RACRadioButton
              className={ratingButtonRecipe({
                selected: selectedRating === index + 1,
                borderLeft: index != 0,
              })}
            >
              {({ isSelected }) => (
                <>
                  {isSelected && <RiCheckLine size={16} aria-hidden="true" />}
                  {index + 1}
                </>
              )}
            </RACRadioButton>
          </RACRadioField>
        ))}
      </Bar>
      <div
        style={{
          display: 'flex',
          justifyContent: 'space-between',
          marginBottom: '1rem',
        }}
      >
        <Text variant="sm" className={labelRecipe()} id={minLabelId}>
          {t('levels.min')}
        </Text>
        <Text variant="sm" className={labelRecipe()} id={maxLabelId}>
          {t('levels.max')}
        </Text>
      </div>
      <Button
        variant="primary"
        size="sm"
        fullWidth
        isDisabled={!selectedRating}
        onPress={onSubmit}
      >
        {t('submit')}
      </Button>
    </Card>
  )
}

const ConfirmationMessage = ({
  onNext,
}: {
  onNext: (hadFocus: boolean) => void
}) => {
  const { t } = useTranslation('rooms', { keyPrefix: 'confirmationMessage' })
  const announce = useScreenReaderAnnounce()
  const headingId = useId()
  useFocusOnMount(headingId, true)

  useEffect(() => {
    announce(t('body'))
  }, [announce, t])

  useEffect(() => {
    const timer = setTimeout(() => {
      onNext(document.activeElement?.id === headingId)
    }, 15000)
    return () => clearTimeout(timer)
  }, [onNext, headingId])
  return (
    <Card
      style={{
        maxWidth: '410px',
        display: 'flex',
        flexDirection: 'column',
        justifyContent: 'center',
      }}
    >
      <VStack gap={0}>
        <H lvl={3} centered id={headingId} tabIndex={-1}>
          {t('heading')}
        </H>
        <Text as="p" variant="paragraph" centered>
          {t('body')}
        </Text>
      </VStack>
    </Card>
  )
}

type RatingMetadata = {
  room_id?: string
}

export const Rating = ({
  metadata: metadataProp,
}: {
  metadata: RatingMetadata
}) => {
  const isAnalyticsEnabled = useIsAnalyticsEnabled()
  const [step, setStep] = useState(0)
  // Set when the user moves to the next card, so that card takes focus.
  // Not on first load. When the thank-you card goes away on its own, the
  // rating card takes focus only if the thank-you card still had it.
  const [moveFocus, setMoveFocus] = useState(false)

  const goToNextStep = () => {
    setMoveFocus(true)
    setStep(step + 1)
  }

  const sessionId = useMemo(() => crypto.randomUUID(), [])

  const metadata = useMemo(
    () => ({
      session_id: sessionId,
      ...metadataProp,
    }),
    [sessionId, metadataProp]
  )

  if (!isAnalyticsEnabled) return

  if (step == 0) {
    return (
      <RateQuality
        onNext={goToNextStep}
        metadata={metadata}
        moveFocus={moveFocus}
      />
    )
  }

  if (step == 1) {
    return (
      <OpenFeedback
        onNext={goToNextStep}
        metadata={metadata}
        moveFocus={moveFocus}
      />
    )
  }

  if (step == 2) {
    return (
      <ConfirmationMessage
        onNext={(hadFocus) => {
          setMoveFocus(hadFocus)
          setStep(0)
        }}
      />
    )
  }
}
