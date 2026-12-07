import { RiPictureInPicture2Line } from '@remixicon/react'
import { MenuItem } from 'react-aria-components'
import { useTranslation } from 'react-i18next'
import { menuRecipe } from '@/primitives/menuRecipe'
import { usePictureInPicture } from '@/features/pip/hooks/usePictureInPicture'
import { useLocalApp } from '@/features/apps/hooks/useLocalApp'

export const PictureInPictureMenuItem = () => {
  const { t } = useTranslation('rooms', { keyPrefix: 'options.items' })
  const { toggle, isOpen, isSupported } = usePictureInPicture()
  // The window replaces the stage, which would reload an open app; a window
  // already open can still be closed.
  const hasLocalApp = !!useLocalApp()

  if (!isSupported || (hasLocalApp && !isOpen)) return null

  return (
    <MenuItem
      className={menuRecipe({ icon: true, variant: 'dark' }).item}
      onAction={toggle}
    >
      <RiPictureInPicture2Line size={20} />
      {t(`pictureInPicture.${isOpen ? 'exit' : 'enter'}`)}
    </MenuItem>
  )
}
