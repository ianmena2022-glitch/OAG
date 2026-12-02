import React from 'react'
import { HashRouter, Routes, Route, Navigate } from 'react-router-dom'
import { useAuthStore, isAdminRole } from './store'
import Login from './pages/Login'
import Dashboard from './pages/Dashboard'
import ExpedientePage from './pages/Expediente'
import AdminPage from './pages/Admin'
import TestingPage from './pages/Testing'
import CRMPage from './pages/CRM'
import DrivePage from './pages/Drive'
import MailsPage from './pages/Mails'
import RevisionesPage from './pages/Revisiones'
import Layout from './components/Layout/Layout'
import Notifications from './components/Notifications'
import UpdateBanner from './components/UpdateBanner'

function PrivateRoute({ children }: { children: React.ReactNode }) {
  const { token } = useAuthStore()
  if (!token) return <Navigate to="/login" replace />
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
          <Route index element={<Dashboard />} />
          <Route path="expediente/:id" element={<ExpedientePage />} />
          <Route path="crm" element={<CRMPage />} />
          <Route path="drive" element={<DrivePage />} />
          <Route path="mails" element={<MailsPage />} />
          <Route path="revisiones" element={<RevisionesPage />} />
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
              <AdminRoute>
                <TestingPage />
              </AdminRoute>
            }
          />
        </Route>
        <Route path="*" element={<Navigate to="/" replace />} />
      </Routes>
    </HashRouter>
  )
}
