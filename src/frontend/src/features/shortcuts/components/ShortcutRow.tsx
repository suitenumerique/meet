import React from 'react'
import { css } from '@/styled-system/css'
import { text } from '@/primitives/Text'
import type { ShortcutDescriptor } from '../catalog'
import { ShortcutBadge } from './ShortcutBadge'
import { useShortcutFormatting } from '../hooks/useShortcutFormatting'
import { useTranslation } from 'react-i18next'
import { useSnapshot } from 'valtio'
import { pushToTalkStore } from '@/stores/pushToTalk'

type ShortcutRowProps = {
  descriptor: ShortcutDescriptor
}

const shortcutCellStyle = css({
  textAlign: 'right',
})

export const ShortcutRow: React.FC<ShortcutRowProps> = ({ descriptor }) => {
  const { t } = useTranslation('rooms', { keyPrefix: 'shortcutsPanel' })
  const { formatVisual, formatForSR } = useShortcutFormatting()
  const { enabled: isPushToTalkEnabled, keyCode: pushToTalkKeyCode } =
    useSnapshot(pushToTalkStore)

  const resolvedCode =
    descriptor.id === 'push-to-talk' && isPushToTalkEnabled
      ? pushToTalkKeyCode
      : descriptor.code

  const visualShortcut = formatVisual(
    descriptor.shortcut,
    resolvedCode,
    descriptor.kind
  )
  const srShortcut = formatForSR(
    descriptor.shortcut,
    resolvedCode,
    descriptor.kind
  )

  return (
    <tr>
      <th scope="row" className={text({ variant: 'body' })}>
        {t(`actions.${descriptor.id}`)}
      </th>
      <td className={shortcutCellStyle}>
        <ShortcutBadge visualLabel={visualShortcut} srLabel={srShortcut} />
      </td>
    </tr>
  )
}
