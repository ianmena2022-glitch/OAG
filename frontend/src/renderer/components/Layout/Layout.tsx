import React from 'react'
import { Outlet } from 'react-router-dom'
import Sidebar from './Sidebar'
import TopBar from './TopBar'
import BannerCorreo from './BannerCorreo'
import IslaEjecuciones from './IslaEjecuciones'

export default function Layout() {
  return (
    <div className="flex h-screen overflow-hidden bg-oag-light">
      <Sidebar />
      <div className="flex flex-col flex-1 overflow-hidden">
        <TopBar />
        <BannerCorreo />
        {/* relative: los elementos absolutos (ej. el input oculto de subir archivos) quedan dentro del
            scroll de main; si no, estiran la ventana y aparece un segundo scroll */}
        <main className="relative flex-1 overflow-auto p-6">
          <Outlet />
        </main>
      </div>
      <IslaEjecuciones />
    </div>
  )
}
