import { useEffect, useState } from 'react'
import { css } from '@/styled-system/css'
import { Text } from '@/primitives'
import { formatElapsedTime } from '../utils/formatElapsedTime'

interface RecordingElapsedTimeProps {
  startedAt: string
  clockOffset: number
}

export const RecordingElapsedTime = ({
  startedAt,
  clockOffset,
}: RecordingElapsedTimeProps) => {
  const [now, setNow] = useState(() => Date.now())

  useEffect(() => {
    const interval = setInterval(() => setNow(Date.now()), 1000)
    return () => clearInterval(interval)
  }, [])

  const elapsed = now + clockOffset - Date.parse(startedAt)
  if (Number.isNaN(elapsed)) return null

  return (
    <Text
      as="span"
      variant="sm"
      aria-hidden="true"
      className={css({
        fontWeight: '500 !important',
        fontVariantNumeric: 'tabular-nums',
      })}
    >
      {formatElapsedTime(elapsed)}
    </Text>
  )
}
