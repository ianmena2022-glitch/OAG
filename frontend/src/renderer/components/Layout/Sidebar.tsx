import logo from '../../assets/logo.png'
﻿import React from 'react'
import { NavLink, useNavigate } from 'react-router-dom'
import { LayoutDashboard, Settings, LogOut, Users, BookOpen, FlaskConical, HardDrive, Mail, ClipboardCheck, BarChart3, Send, CalendarDays, Briefcase } from 'lucide-react'
import { useAuthStore, isAdminRole, esEquipo, esSyngenta, useAnioStore } from '../../store'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { mailAPI, crmAPI, expedientesAPI } from '../../lib/api'
import { cn } from '../../lib/utils'
import Avisos from '../Avisos'

export default function Sidebar() {
  const { user, logout } = useAuthStore()
  const { data: mailEstado } = useQuery<any>({
    queryKey: ['mail-estado'], queryFn: () => mailAPI.estado().then((r) => r.data), refetchInterval: 60_000,
    enabled: !esSyngenta(user?.role),
  })
  const { data: revisiones } = useQuery<any[]>({
    queryKey: ['revisiones'], queryFn: () => crmAPI.revisiones().then((r) => r.data),
    enabled: esEquipo(user?.role), refetchInterval: 60_000,
  })
  const { data: misDS = [] } = useQuery<any[]>({
    queryKey: ['mis-distribuidores'], queryFn: () => crmAPI.misDistribuidores().then((r) => r.data),
    enabled: !esSyngenta(user?.role), refetchInterval: 60_000,
  })
  const misUrgentes = misDS.filter((d) => d.urgencia === 0).length
  // El menú muestra solo lo que usa cada uno según su función en los distribuidores (el admin ve todo)
  const { data: fn } = useQuery<{ front: number; back: number; supervisor: number }>({
    queryKey: ['mis-funciones'], queryFn: () => crmAPI.misFunciones().then((r) => r.data),
    enabled: !esSyngenta(user?.role), staleTime: 60_000,
  })
  const admin = isAdminRole(user?.role)
  const esFront = admin || (fn?.front ?? 0) > 0
  const esSupervisor = admin || (fn?.supervisor ?? 0) > 0
  const navigate = useNavigate()

  const handleLogout = () => {
    logout()
    navigate('/login')
  }

  return (
    <div className="w-56 h-full bg-oag-dark flex flex-col flex-shrink-0">
      {/* Logo */}
      <div className="px-5 py-5 border-b border-white/10">
        <div className="flex items-center gap-2.5">
          <img src={logo} alt="O&G" className="w-9 h-9 bg-white rounded-full" />
          <div>
            <div className="text-white font-bold text-lg tracking-tight leading-none">O&amp;G</div>
            <div className="text-oag-teal text-[10px] mt-1 font-semibold leading-tight uppercase">Auditoría de facturación Syngenta</div>
          </div>
        </div>
        <SelectorAnio />
      </div>

      {/* Nav */}
      {/* Con scroll propio: en pantallas bajas "Cerrar sesión" quedaba cortado abajo */}
      <nav className="flex-1 min-h-0 overflow-y-auto [scrollbar-width:thin] [scrollbar-color:rgba(255,255,255,0.25)_transparent] px-3 py-4 space-y-0.5">
        {(admin || esSyngenta(user?.role)) && <NavLink
          to={esSyngenta(user?.role) ? '/syngenta' : '/panel'}
          className={({ isActive }) =>
            cn(
              'flex items-center gap-2.5 px-3 py-2 rounded text-sm transition-colors',
              isActive
                ? 'bg-white/15 text-white font-medium'
                : 'text-white/70 hover:bg-white/10 hover:text-white'
            )
          }
        >
          <BarChart3 size={15} />
          Dashboard
        </NavLink>}

        {!esSyngenta(user?.role) && esFront && (
          <NavLink
            to="/mis-distribuidores"
            className={({ isActive }) =>
              cn('flex items-center gap-2.5 px-3 py-2 rounded text-sm transition-colors',
                isActive ? 'bg-white/15 text-white font-medium' : 'text-white/70 hover:bg-white/10 hover:text-white')}
          >
            <Briefcase size={15} />
            <span className="flex-1">Mis distribuidores</span>
            {misUrgentes > 0 && <span className="text-[10px] bg-oag-accent text-oag-blue font-bold rounded-full px-1.5">{misUrgentes}</span>}
          </NavLink>
        )}

        {!esSyngenta(user?.role) && (
          <NavLink
            to="/"
            end
            className={({ isActive }) =>
              cn(
                'flex items-center gap-2.5 px-3 py-2 rounded text-sm transition-colors',
                isActive
                  ? 'bg-white/15 text-white font-medium'
                  : 'text-white/70 hover:bg-white/10 hover:text-white'
              )
            }
          >
            <LayoutDashboard size={15} />
            Distribuidores
          </NavLink>
        )}

        {admin && (<>
        <NavLink
          to="/syngenta"
          className={({ isActive }) =>
            cn(
              'flex items-center gap-2.5 px-3 py-2 rounded text-sm transition-colors',
              isActive
                ? 'bg-white/15 text-white font-medium'
                : 'text-white/70 hover:bg-white/10 hover:text-white'
            )
          }
        >
          <Send size={15} />
          Portal Syngenta
        </NavLink>
        </>)}

        {!esSyngenta(user?.role) && esFront && (
          <NavLink
            to="/agenda"
            className={({ isActive }) =>
              cn('flex items-center gap-2.5 px-3 py-2 rounded text-sm transition-colors',
                isActive ? 'bg-white/15 text-white font-medium' : 'text-white/70 hover:bg-white/10 hover:text-white')}
          >
            <CalendarDays size={15} />
            Agenda
          </NavLink>
        )}

        {!esSyngenta(user?.role) && (
          <NavLink
            to="/drive"
            className={({ isActive }) =>
              cn(
                'flex items-center gap-2.5 px-3 py-2 rounded text-sm transition-colors',
                isActive
                  ? 'bg-white/15 text-white font-medium'
                  : 'text-white/70 hover:bg-white/10 hover:text-white'
              )
            }
          >
            <HardDrive size={15} />
            Drive
          </NavLink>
        )}

        {!esSyngenta(user?.role) && esFront && (
          <NavLink
            to="/mails"
            className={({ isActive }) =>
              cn(
                'flex items-center gap-2.5 px-3 py-2 rounded text-sm transition-colors',
                isActive
                  ? 'bg-white/15 text-white font-medium'
                  : 'text-white/70 hover:bg-white/10 hover:text-white'
              )
            }
          >
            <Mail size={15} />
            Mails
            {(mailEstado?.pendientes ?? 0) > 0 && (
              <span className="ml-auto text-[10px] bg-oag-accent text-oag-dark font-bold rounded-full px-1.5">{mailEstado.pendientes}</span>
            )}
          </NavLink>
        )}

        {esEquipo(user?.role) && esSupervisor && (
          <NavLink
            to="/en-supervision"
            className={({ isActive }) =>
              cn(
                'flex items-center gap-2.5 px-3 py-2 rounded text-sm transition-colors',
                isActive
                  ? 'bg-white/15 text-white font-medium'
                  : 'text-white/70 hover:bg-white/10 hover:text-white'
              )
            }
          >
            <ClipboardCheck size={15} />
            En supervisión
            {(revisiones?.length ?? 0) > 0 && (
              <span className="ml-auto text-[10px] bg-oag-accent text-oag-dark font-bold rounded-full px-1.5">{revisiones.length}</span>
            )}
          </NavLink>
        )}

        <NavLink
          to="/admin"
          className={({ isActive }) =>
            cn(
              'flex items-center gap-2.5 px-3 py-2 rounded text-sm transition-colors',
              isActive
                ? 'bg-white/15 text-white font-medium'
                : 'text-white/70 hover:bg-white/10 hover:text-white',
              !isAdminRole(user?.role) && 'hidden'
            )
          }
        >
          <Settings size={15} />
          Administración
        </NavLink>

        <NavLink
          to="/testing"
          className={({ isActive }) =>
            cn(
              'flex items-center gap-2.5 px-3 py-2 rounded text-sm transition-colors',
              isActive
                ? 'bg-white/15 text-white font-medium'
                : 'text-white/70 hover:bg-white/10 hover:text-white',
              !esEquipo(user?.role) && 'hidden'
            )
          }
        >
          <FlaskConical size={15} />
          Testing
        </NavLink>
      </nav>

      {/* User info + logout */}
      <div className="px-3 py-3 border-t border-white/10 flex-shrink-0">
        {!esSyngenta(user?.role) && <Avisos />}
        <div className="px-3 mt-2 mb-2">
          <div className="text-white text-xs font-medium truncate">{user?.nombre}</div>
          <div className="text-oag-teal/80 text-xs truncate">{user?.email}</div>
          <span className="inline-block mt-1 text-xs bg-white/10 text-white/70 px-2 py-0.5 rounded">
            {user?.role === 'ADMIN' ? 'Administrador' : user?.role === 'SYNGENTA' ? 'Syngenta' : 'Equipo O&G'}
          </span>
        </div>
        <button
          onClick={handleLogout}
          className="flex items-center gap-2 px-3 py-2 w-full text-oag-teal/80 hover:text-white hover:bg-white/10 rounded text-sm transition-colors"
        >
          <LogOut size={14} />
          Cerrar sesión
        </button>
      </div>
    </div>
  )
}

/** Año de trabajo: toda la app muestra solo los distribuidores de ese año ("Todos" = sin filtro). */
function SelectorAnio() {
  const { anio, setAnio } = useAnioStore()
  const qc = useQueryClient()
  const { data: anios = [] } = useQuery<number[]>({ queryKey: ['anios-disponibles'], queryFn: () => expedientesAPI.anios().then((r) => r.data), staleTime: 300_000 })
  const actual = new Date().getFullYear()
  const opciones = [...new Set([actual, ...anios, ...(anio ? [Number(anio)] : [])])].sort((a, b) => b - a)
  return (
    <>
    <label className="block mt-3 mb-1 text-[10px] font-semibold uppercase tracking-wide text-white/60">Período</label>
    <select className="w-full bg-white/10 text-white text-sm rounded px-2 py-1.5 border border-white/20 focus:outline-none"
      value={anio} title="Año: la app muestra solo los distribuidores de este año"
      onChange={(e) => { setAnio(e.target.value); qc.invalidateQueries({ predicate: (q) => q.queryKey[0] !== 'anios-disponibles' }) }}>
      {opciones.map((a) => <option key={a} value={a} className="text-black">{a}</option>)}
      <option value="" className="text-black">Todos los años</option>
    </select>
    </>
  )
}
