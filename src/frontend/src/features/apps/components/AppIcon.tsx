import { RiApps2Line } from '@remixicon/react'
import { Icon } from '@/primitives'

/** An app's icon, or a generic apps icon where APPS names no bundled one. */
export const AppIcon = ({ name }: { name: string }) => (
  <Icon
    name={name}
    fallback={<RiApps2Line size={24} aria-hidden="true" focusable="false" />}
  />
)
