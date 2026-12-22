import type {
  ApiAccessLevel,
  RoomConfiguration,
} from '@/features/rooms/api/ApiRoom'

export type ApiUser = {
  id: string
  email: string
  full_name: string
  last_name: string
  language: string
  timezone: string
  default_room_access_level?: ApiAccessLevel | null
  default_room_configuration?: RoomConfiguration | null
}
