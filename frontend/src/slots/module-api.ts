/**
 * What external modules can import from core, by the name they import it from: a promise that belongs to the
 * module API (backend/modules/contract.py). Removing something raises API_VERSION, adding something needs a name in
 * ADDITIONS. module-host.ts provides these things, module.vite.config.ts replaces the imports when a module is built.
 * This file has no imports, because the build tool reads it too.
 */
export const MODULE_API = {
  "react": [
    "Children", "Component", "Fragment", "Suspense", "cloneElement", "createContext", "createElement", "createRef", "forwardRef",
    "isValidElement", "lazy", "memo", "startTransition", "use", "useCallback", "useContext", "useDeferredValue", "useEffect", "useId",
    "useImperativeHandle", "useLayoutEffect", "useMemo", "useReducer", "useRef", "useState", "useSyncExternalStore", "useTransition",
  ],
  "react/jsx-runtime": ["Fragment", "jsx", "jsxs"],
  "react-router": ["Link", "NavLink", "Navigate", "useLocation", "useNavigate", "useParams", "useSearchParams"],
  "react-i18next": ["Trans", "useTranslation"],
  "@/slots/slot-manager": [
    "registerEntryAction", "registerListAction", "registerPage", "registerPublicPage", "registerScanHandler", "registerSettingPage", "registerSlot",
    "registerUserSettingPage",
  ],
  "@/utils/api/base": ["ApiError", "deleteData", "downloadFile", "fetchData", "getApiUrl", "getMediaUrl", "patchData", "postData", "putData"],
  "@/hooks/use-can": ["useAccess", "useCan"],
  "@/hooks/use-selected-inventory": ["useSelectedInventory"],
  "@/layouts/BaseScreen": ["default"],
  "@/components/auth/session-guard": ["SessionGuard"],
  "@/components/avatar": ["Avatar"],
  "@/components/ui/button": ["Button"],
  "@/components/ui/dialog": ["Dialog", "DialogClose", "DialogContent", "DialogDescription", "DialogFooter", "DialogHeader", "DialogTitle", "DialogTrigger"],
  "@/components/ui/field": ["Field", "FieldDescription", "FieldError", "FieldGroup", "FieldLabel"],
  "@/components/ui/input": ["Input"],
  "@/components/ui/switch": ["Switch"],
  "@/components/ui/textarea": ["Textarea"],
} as const

/** Where module-host.ts puts it in the page. */
export const MODULE_API_GLOBAL = "__OPENINVENTO_MODULE_API__"
