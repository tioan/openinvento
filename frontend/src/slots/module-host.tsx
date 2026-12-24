import * as React from "react"
import * as jsxRuntime from "react/jsx-runtime"
import { Trans, useTranslation } from "react-i18next"
import { Link, NavLink, Navigate, useLocation, useNavigate, useParams, useSearchParams } from "react-router"

import { SessionGuard } from "@/components/auth/session-guard"
import { Button } from "@/components/ui/button"
import { Dialog, DialogClose, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle, DialogTrigger } from "@/components/ui/dialog"
import { Field, FieldDescription, FieldError, FieldGroup, FieldLabel } from "@/components/ui/field"
import { Input } from "@/components/ui/input"
import { Switch } from "@/components/ui/switch"
import { Textarea } from "@/components/ui/textarea"
import { useAccess, useCan } from "@/hooks/use-can"
import { useSelectedInventory } from "@/hooks/use-selected-inventory"
import BaseScreen from "@/layouts/BaseScreen"
import { ApiError, deleteData, downloadFile, fetchData, getApiUrl, getMediaUrl, patchData, postData, putData } from "@/utils/api/base"

import { MODULE_API, MODULE_API_GLOBAL } from "./module-api"
import { ModuleErrorBoundary } from "./ModuleErrorBoundary"
import {
  registerPage,
  registerScanHandler,
  registerSettingPage,
  registerSlot,
  registerUserSettingPage,
} from "./slot-manager"

type Provided = { [Source in keyof typeof MODULE_API]: Record<(typeof MODULE_API)[Source][number], unknown> }

/** Shows a message in place of a component of a module that fails, instead of the error page for everything. */
function guarded<Props extends object>(module: string, Component: React.ComponentType<Props>): React.ComponentType<Props> {
  return function GuardedModuleComponent(props: Props) {
    return <ModuleErrorBoundary module={module}><Component {...props} /></ModuleErrorBoundary>
  }
}

const provided: Provided = {
  "react": React,
  "react/jsx-runtime": jsxRuntime,
  "react-router": { Link, NavLink, Navigate, useLocation, useNavigate, useParams, useSearchParams },
  "react-i18next": { Trans, useTranslation },
  "@/slots/slot-manager": {
    registerPage: (page: Parameters<typeof registerPage>[0]) => registerPage({ ...page, component: guarded(page.module, page.component) }),
    registerScanHandler: (module: string, component: React.ComponentType) => registerScanHandler(module, guarded(module, component)),
    registerSettingPage: (page: Parameters<typeof registerSettingPage>[0]) => registerSettingPage({ ...page, component: guarded(page.module, page.component) }),
    registerSlot: ((name, module, component) => registerSlot(name, module, guarded(module, component))) satisfies typeof registerSlot,
    registerUserSettingPage: (page: Parameters<typeof registerUserSettingPage>[0]) => registerUserSettingPage({ ...page, component: guarded(page.module, page.component) }),
  },
  "@/utils/api/base": { ApiError, deleteData, downloadFile, fetchData, getApiUrl, getMediaUrl, patchData, postData, putData },
  "@/hooks/use-can": { useAccess, useCan },
  "@/hooks/use-selected-inventory": { useSelectedInventory },
  "@/layouts/BaseScreen": { default: BaseScreen },
  "@/components/auth/session-guard": { SessionGuard },
  "@/components/ui/button": { Button },
  "@/components/ui/dialog": { Dialog, DialogClose, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle, DialogTrigger },
  "@/components/ui/field": { Field, FieldDescription, FieldError, FieldGroup, FieldLabel },
  "@/components/ui/input": { Input },
  "@/components/ui/switch": { Switch },
  "@/components/ui/textarea": { Textarea },
}

/** Has to run before the first external module is loaded. */
export function provideModuleApi() {
  Object.defineProperty(globalThis, MODULE_API_GLOBAL, { value: Object.freeze(provided), configurable: true })
}
