import { ResourceScreen } from "../components/ResourceScreen"
import * as configs from "./configs"
import { useAuth } from "../lib/auth"
import { isBeds24ITAdmin } from "../lib/beds24Settings"
import PageBookingAction from "../components/PageBookingAction"
import SalesChannels from "./SalesChannels"

export type ConfigName = keyof typeof configs

/** A ResourceScreen picked by config name, so the generic list screens and
 *  their configs load with the first route that needs them, not the shell. */
export default function ConfiguredScreen({ config }: { config: ConfigName }) {
  const { roles } = useAuth()
  // Hotel users receive a safe list DTO, never the generic credential drawer.
  if (config === "channelManagerConfig" && !isBeds24ITAdmin(roles))
    return <SalesChannels overview />
  return <ResourceScreen config={configs[config]} headerAction={config === "reservationsConfig" ? <PageBookingAction /> : undefined} />
}
