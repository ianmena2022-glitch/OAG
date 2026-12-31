import { app, shell, screen, BrowserWindow, ipcMain } from 'electron'
import { join } from 'path'
import { mkdirSync, writeFileSync } from 'fs'
import { electronApp, optimizer, is } from '@electron-toolkit/utils'
import { autoUpdater } from 'electron-updater'

function createWindow(): void {
  // En una pantalla chica (o con zoom de Windows) la ventana no puede ser más grande que la pantalla
  const { width, height } = screen.getPrimaryDisplay().workAreaSize
  const mainWindow = new BrowserWindow({
    width: Math.min(1440, width),
    height: Math.min(900, height),
    minWidth: Math.min(1024, width),
    minHeight: Math.min(560, height),
    show: false,
    backgroundColor: '#F5F6F8',
    titleBarStyle: 'default',
    autoHideMenuBar: true,
    icon: join(__dirname, '../../resources/icon.ico'),
    webPreferences: {
      preload: join(__dirname, '../preload/index.js'),
      sandbox: false,
      contextIsolation: true,
    },
  })

  mainWindow.on('ready-to-show', () => {
    mainWindow.show()
    mainWindow.setTitle('O&G — Sistema de Auditorías Comerciales')
  })

  // F12 abre DevTools (útil para debug)
  mainWindow.webContents.on('before-input-event', (_, input) => {
    if (input.key === 'F12') {
      mainWindow.webContents.toggleDevTools()
    }
  })

  mainWindow.webContents.setWindowOpenHandler((details) => {
    shell.openExternal(details.url)
    return { action: 'deny' }
  })

  if (is.dev && process.env['ELECTRON_RENDERER_URL']) {
    mainWindow.loadURL(process.env['ELECTRON_RENDERER_URL'])
  } else {
    mainWindow.loadFile(join(__dirname, '../renderer/index.html'))
  }
}

// ── Auto-updater ─────────────────────────────────────────────────────────────
function setupAutoUpdater(win: BrowserWindow) {
  // No molestar en desarrollo
  if (is.dev) return

  autoUpdater.autoDownload = true
  autoUpdater.autoInstallOnAppQuit = true

  autoUpdater.on('checking-for-update', () => {
    win.webContents.send('update:checking')
  })

  autoUpdater.on('update-available', (info) => {
    win.webContents.send('update:available', {
      version: info.version,
      releaseDate: info.releaseDate,
    })
  })

  autoUpdater.on('update-not-available', () => {
    win.webContents.send('update:not-available')
  })

  autoUpdater.on('download-progress', (progress) => {
    win.webContents.send('update:progress', {
      percent: Math.round(progress.percent),
      transferred: progress.transferred,
      total: progress.total,
      bytesPerSecond: progress.bytesPerSecond,
    })
  })

  autoUpdater.on('update-downloaded', (info) => {
    win.webContents.send('update:ready', { version: info.version })
  })

  autoUpdater.on('error', (err) => {
    win.webContents.send('update:error', err.message)
  })

  // Verificar al arrancar (5 seg de delay para que cargue la UI)
  setTimeout(() => autoUpdater.checkForUpdates(), 5000)

  // Re-verificar cada 4 horas
  setInterval(() => autoUpdater.checkForUpdates(), 4 * 60 * 60 * 1000)
}

// IPC: guardar una tabla como Excel en Escritorio/O&G/<DS>/ y abrirla
const limpiarNombre = (t: string) => (t || 'sin nombre').replace(/[\\/:*?"<>|]+/g, ' ').replace(/\s+/g, ' ').trim()
ipcMain.handle('excel:abrir', async (_e, { ds, nombre, data }: { ds: string; nombre: string; data: ArrayBuffer }) => {
  const dir = join(app.getPath('desktop'), 'O&G', limpiarNombre(ds))
  mkdirSync(dir, { recursive: true })
  const base = limpiarNombre(nombre).replace(/\.xlsx$/i, '')
  let ruta = join(dir, `${base}.xlsx`)
  try {
    writeFileSync(ruta, Buffer.from(data))
  } catch {
    // Si el archivo anterior está abierto en Excel, se guarda uno nuevo con hora
    const hora = new Date().toTimeString().slice(0, 8).replace(/:/g, '.')
    ruta = join(dir, `${base} (${hora}).xlsx`)
    writeFileSync(ruta, Buffer.from(data))
  }
  const err = await shell.openPath(ruta)
  if (err) throw new Error(err)
  return ruta
})

// IPC: el renderer pide instalar la actualización ahora
ipcMain.handle('update:install', () => {
  autoUpdater.quitAndInstall(true, true) // silencioso + reabrir la app
})

// IPC: reintentar verificación manual (útil si la primera falló por red/GitHub)
ipcMain.handle('update:check', () => {
  return autoUpdater.checkForUpdates().catch((err) => {
    console.error('[update:check]', err)
    return { error: err?.message || String(err) }
  })
})

app.whenReady().then(() => {
  electronApp.setAppUserModelId('com.ogsa.auditoria')

  app.on('browser-window-created', (_, window) => {
    optimizer.watchWindowShortcuts(window)
  })

  createWindow()
  const win = BrowserWindow.getAllWindows()[0]
  if (win) setupAutoUpdater(win)

  app.on('activate', function () {
    if (BrowserWindow.getAllWindows().length === 0) createWindow()
  })
})

app.on('window-all-closed', () => {
  if (process.platform !== 'darwin') {
    app.quit()
  }
})

// IPC: obtener URL del backend
ipcMain.handle('get-backend-url', () => {
  return process.env['BACKEND_URL'] || 'https://ogsa.up.railway.app'
})
