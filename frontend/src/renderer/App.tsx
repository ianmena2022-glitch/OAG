import React from 'react'
import { HashRouter, Routes, Route, Navigate } from 'react-router-dom'
import { useAuthStore, isAdminRole } from './store'
import Login from './pages/Login'
import Dashboard from './pages/Dashboard'
import ExpedientePage from './pages/Expediente'
import AdminPage from './pages/Admin'
import TestingPage from './pages/Testing'
import DrivePage from './pages/Drive'
import AgendaPage from './pages/Agenda'
import MailsPage from './pages/Mails'
import RevisionesPage from './pages/Revisiones'
import PanelPage from './pages/Panel'
import MisDistribuidores from './pages/MisDistribuidores'
import SyngentaPage from './pages/Syngenta'
import Layout from './components/Layout/Layout'
import Notifications from './components/Notifications'
import DialogoTexto from './components/DialogoTexto'
import UpdateBanner from './components/UpdateBanner'

function PrivateRoute({ children }: { children: React.ReactNode }) {
  const { token } = useAuthStore()
  if (!token) return <Navigate to="/login" replace />
  return <>{children}</>
}

/** La cuenta de Syngenta solo ve su dashboard: el resto la manda ahí. */
function SoloEquipo({ children }: { children: React.ReactNode }) {
  const { user } = useAuthStore()
  if (user?.role === 'SYNGENTA') return <Navigate to="/syngenta" replace />
  return <>{children}</>
}

/** Portal Syngenta: la cuenta de Syngenta y el admin; el equipo no lo ve. */
function SoloSyngentaOAdmin({ children }: { children: React.ReactNode }) {
  const { user } = useAuthStore()
  if (user?.role !== 'SYNGENTA' && !isAdminRole(user?.role)) return <Navigate to="/" replace />
  return <>{children}</>
}

function AdminRoute({ children }: { children: React.ReactNode }) {
  const { user } = useAuthStore()
  if (!user || !isAdminRole(user.role)) return <Navigate to="/" replace />
  return <>{children}</>
}

export default function App() {
  return (
    <HashRouter>
      <Notifications />
      <DialogoTexto />
      <UpdateBanner />
      <Routes>
        <Route path="/login" element={<Login />} />
        <Route
          path="/"
          element={
            <PrivateRoute>
              <Layout />
            </PrivateRoute>
          }
        >
          <Route index element={<SoloEquipo><Dashboard /></SoloEquipo>} />
          <Route path="expediente/:id" element={<SoloEquipo><ExpedientePage /></SoloEquipo>} />
          <Route path="crm" element={<Navigate to="/panel?tab=crm" replace />} />
          <Route path="drive" element={<SoloEquipo><DrivePage /></SoloEquipo>} />
          <Route path="mis-distribuidores" element={<SoloEquipo><MisDistribuidores /></SoloEquipo>} />
          <Route path="agenda" element={<SoloEquipo><AgendaPage /></SoloEquipo>} />
          <Route path="mails" element={<SoloEquipo><MailsPage /></SoloEquipo>} />
          <Route path="en-supervision" element={<SoloEquipo><RevisionesPage /></SoloEquipo>} />
          <Route path="revisiones" element={<Navigate to="/en-supervision" replace />} />
          <Route path="panel" element={<SoloEquipo><PanelPage /></SoloEquipo>} />
          <Route path="syngenta" element={<SoloSyngentaOAdmin><SyngentaPage /></SoloSyngentaOAdmin>} />
          <Route
            path="admin"
            element={
              <AdminRoute>
                <AdminPage />
              </AdminRoute>
            }
          />
          <Route
            path="testing"
            element={
              <SoloEquipo>
                <TestingPage />
              </SoloEquipo>
            }
          />
        </Route>
        <Route path="*" element={<Navigate to="/" replace />} />
      </Routes>
    </HashRouter>
  )
}
