import React from 'react'
import { useLocation, useNavigate } from 'react-router-dom'
import { ChevronRight } from 'lucide-react'
import EnVivo from './EnVivo'

/** El contenido cambia según la pantalla; el canal en vivo queda siempre montado. */
export default function TopBar() {
  return (
    <div className="h-11 bg-white border-b border-oag-border flex items-center gap-4 px-6 flex-shrink-0">
      <Migas />
      <EnVivo />
    </div>
  )
}

function Migas() {
  const location = useLocation()
  const navigate = useNavigate()

  const segments = location.pathname.split('/').filter(Boolean)

  // Secciones sueltas: solo su nombre; distribuidor/admin cuelgan de "Distribuidores"
  const SECCIONES: Record<string, string> = {
    panel: 'Dashboard', syngenta: 'Portal Syngenta', crm: 'CRM', drive: 'Drive', agenda: 'Agenda', 'mis-distribuidores': 'Mis distribuidores', mails: 'Mails', revisiones: 'En supervisión', 'en-supervision': 'En supervisión', testing: 'Testing',
  }
  if (SECCIONES[segments[0]]) {
    return (
      <>
        <span className="text-xs text-oag-text font-medium">{SECCIONES[segments[0]]}</span>
      </>
    )
  }
  const crumbs = [{ label: 'Distribuidores', path: '/' }]
  if (segments[0] === 'expediente' && segments[1]) {
    crumbs.push({ label: `Distribuidor #${segments[1]}`, path: '' })
  }
  if (segments[0] === 'admin') {
    crumbs.push({ label: 'Administración', path: '' })
  }

  return (
    <>
      <div className="flex items-center gap-1.5 text-xs text-oag-muted">
        {crumbs.map((crumb, i) => (
          <React.Fragment key={i}>
            {i > 0 && <ChevronRight size={12} className="text-oag-border" />}
            {crumb.path ? (
              <button
                className="hover:text-oag-text transition-colors"
                onClick={() => navigate(crumb.path)}
              >
                {crumb.label}
              </button>
            ) : (
              <span className="text-oag-text font-medium">{crumb.label}</span>
            )}
          </React.Fragment>
        ))}
      </div>
    </>
  )
}
