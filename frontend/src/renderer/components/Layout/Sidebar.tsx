import logo from '../../assets/logo.png'
﻿import React from 'react'
import { NavLink, useNavigate } from 'react-router-dom'
import { LayoutDashboard, Settings, LogOut, Users, BookOpen, FlaskConical, Contact, HardDrive, Mail, ClipboardCheck, BarChart3, Send } from 'lucide-react'
import { useAuthStore, isAdminRole, esRevisor, esSyngenta } from '../../store'
import { useQuery } from '@tanstack/react-query'
import { mailAPI, crmAPI } from '../../lib/api'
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
    enabled: esRevisor(user?.role), refetchInterval: 60_000,
  })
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
            <div className="text-oag-teal text-xs mt-1 font-light">Sistema de Auditorías</div>
          </div>
        </div>
      </div>

      {/* Nav */}
      <nav className="flex-1 px-3 py-4 space-y-0.5">
        <NavLink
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
        </NavLink>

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

        {!esSyngenta(user?.role) && (<>
        <NavLink
          to="/crm"
          className={({ isActive }) =>
            cn(
              'flex items-center gap-2.5 px-3 py-2 rounded text-sm transition-colors',
              isActive
                ? 'bg-white/15 text-white font-medium'
                : 'text-white/70 hover:bg-white/10 hover:text-white'
            )
          }
        >
          <Contact size={15} />
          CRM
        </NavLink>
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
          Vista Syngenta
        </NavLink>
        </>)}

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

        {!esSyngenta(user?.role) && (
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

        {esRevisor(user?.role) && (
          <NavLink
            to="/revisiones"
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
            Revisiones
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
              !isAdminRole(user?.role) && 'hidden'
            )
          }
        >
          <FlaskConical size={15} />
          Testing
        </NavLink>
        {!esSyngenta(user?.role) && <Avisos />}
      </nav>

      {/* User info + logout */}
      <div className="px-3 py-4 border-t border-white/10">
        <div className="px-3 mb-3">
          <div className="text-white text-xs font-medium truncate">{user?.nombre}</div>
          <div className="text-oag-teal/80 text-xs truncate">{user?.email}</div>
          <span className="inline-block mt-1 text-xs bg-white/10 text-white/70 px-2 py-0.5 rounded">
            {user?.role === 'ADMIN' ? 'Administrador'
              : user?.role === 'TECNICO' ? 'Técnico'
              : user?.role === 'REVISOR' ? 'Revisor'
              : user?.role === 'LECTOR' ? 'Solo lectura'
              : user?.role === 'SYNGENTA' ? 'Syngenta'
              : 'Auditor'}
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
