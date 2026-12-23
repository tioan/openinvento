import { BellRing } from "lucide-react"
import { registerUserSettingPage } from "@/slots/slot-manager"
import ChannelSettings from "./ChannelSettings"

registerUserSettingPage({
  module: "notifications",
  path: "notifications",
  component: ChannelSettings,
  titleKey: "modules.notifications.channels.title",
  descriptionKey: "modules.notifications.channels.description",
  icon: BellRing,
})
