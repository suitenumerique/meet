import { RiApps2Line } from '@remixicon/react'
import { Icon } from '@/primitives'

/**
 * An app's icon from APPS, which nothing checks against the bundled icons: a name
 * with no file under assets/icons gets a generic apps glyph instead of none.
 */
export const AppIcon = ({ name }: { name: string }) => (
  <Icon
    name={name}
    fallback={<RiApps2Line size={24} aria-hidden="true" focusable="false" />}
  />
)
