import { BellRing, Webhook } from "lucide-react"
import { registerSettingPage, registerUserSettingPage } from "@/slots/slot-manager"
import ChannelSettings from "./ChannelSettings"
import WebhookSettings from "./WebhookSettings"

registerUserSettingPage({
  module: "notifications",
  path: "notifications",
  component: ChannelSettings,
  titleKey: "modules.notifications.channels.title",
  descriptionKey: "modules.notifications.channels.description",
  icon: BellRing,
})

registerSettingPage({
  module: "notifications",
  path: "webhooks",
  component: WebhookSettings,
  titleKey: "modules.notifications.webhooks.title",
  descriptionKey: "modules.notifications.webhooks.description",
  icon: Webhook,
})
