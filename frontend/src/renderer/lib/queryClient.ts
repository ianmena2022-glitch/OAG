import { QueryClient } from '@tanstack/react-query'

export const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      retry: 1,
      staleTime: 30000,
    },
  },
})

/** Después de cualquier cambio (POST/PUT/DELETE) se vuelven a pedir los datos que están en pantalla,
 *  así ninguna parte queda mostrando el estado anterior. Agrupa los cambios seguidos en una sola recarga. */
let pendiente: ReturnType<typeof setTimeout> | null = null
export function refrescarTodo() {
  if (pendiente) clearTimeout(pendiente)
  pendiente = setTimeout(() => { pendiente = null; queryClient.invalidateQueries() }, 250)
}
