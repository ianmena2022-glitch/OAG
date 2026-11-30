/// <reference types="vite/client" />

interface ImportMetaEnv {
  /** URL del backend cuando la app corre en el navegador (modo web local). */
  readonly VITE_BACKEND_URL?: string
}
