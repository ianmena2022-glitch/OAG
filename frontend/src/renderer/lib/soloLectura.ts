import { createContext, useContext } from 'react'

/** Dentro de un expediente: si el usuario NO puede modificarlo (rol de solo
 *  lectura, o auditor con el expediente en revisión). El backend igual lo controla. */
export const SoloLecturaContext = createContext<string | null>(null)
export const useSoloLectura = () => useContext(SoloLecturaContext)
