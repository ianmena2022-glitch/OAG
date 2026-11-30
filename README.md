# OAG — Sistema de Auditorías Comerciales

Sistema para auditar distribuidores (DS) de Syngenta Argentina.

## Arquitectura

- **Backend**: FastAPI + PostgreSQL (Railway)
- **Frontend**: Electron + React (distribuible como .exe)
- **IA**: Claude Opus 5.5 / Sonnet 5.5 (Anthropic) para clasificación, normalización y justificaciones

## Pasos de auditoría

| Paso | Nombre | Descripción |
|------|--------|-------------|
| 1 | Cruce de BD | Bajada de gestión vs comprobantes emitidos (ARCA) |
| 2 | Análisis Producto Ventas | Rankings, muestreo, clasificación IA, tabla apertura |
| 3 | Cruce CRM | Agroquímicos Syngenta vs reporte CRM |
| 4 | Análisis Compras | Comprobantes recibidos, resumen por proveedor |
| 5 | Informe Ejecutivo | Excel con 3 anexos (top 90% compras, agroquímicos, CRM) |
| 6 | Informe con Glosario | Igual al 5 con nombres estandarizados por IA |

## Setup Backend (Railway)

1. Crear proyecto en Railway
2. Agregar PostgreSQL plugin
3. Agregar variables de entorno:
   - `DATABASE_URL` (automático desde PostgreSQL plugin)
   - `JWT_SECRET_KEY` (string aleatorio largo)
   - `ANTHROPIC_API_KEY` (de console.anthropic.com)
   - `ADMIN_INITIAL_PASSWORD` (opcional, solo para crear el primer admin)
4. Deploy desde GitHub conectando el repo

## Infraestructura Railway (IaC)

La configuración del servicio en Railway (Dockerfile, healthcheck, reintentos,
volumen `/data`) vive en `.railway/railway.ts`. Las variables de entorno NO se
manejan ahí (quedan en Railway).

```bash
npm install                 # instala el SDK `railway`
railway config plan         # ver diferencias contra Railway
railway config apply        # aplicar
```

En Windows, `railway config plan` falla con "requires Railway CLI 5.42.1 or
newer" aunque la CLI sea más nueva: el SDK no encuentra el ejecutable. Desde Git
Bash, pasarle la ruta del .exe en la variable `_`:

```bash
EXE="$APPDATA/npm/node_modules/@railway/cli/bin/railway.exe"
_="$EXE" "$EXE" config plan
```

## Setup Frontend (.exe)

```bash
cd frontend
npm install
npm run dev          # desarrollo
npm run dist:win     # compilar .exe
```

El .exe resultante estará en `frontend/release/`.

## Credenciales iniciales

Si la base no tiene ningún admin, el primer arranque crea uno:
- Email: `ADMIN_EMAIL` (default `admin@ogsa.com`)
- Contraseña: `ADMIN_INITIAL_PASSWORD`. Si no está seteada, se genera una
  aleatoria y se imprime **una sola vez** en los logs del deploy.

Si ya existe un admin, el arranque no toca su contraseña.
**Cambiar la contraseña en el primer ingreso.**

## Modelos de IA

- `CLAUDE_MODEL` (default `claude-opus-5-5`): validación, parser de columnas y "Revisar con IA".
- `CLAUDE_MODEL_CHEAP` (default `claude-sonnet-5-5`): clasificación de agroquímicos y justificaciones. Si falla, cae a `CLAUDE_MODEL`.

## Configuración del backend URL en el .exe

Por defecto el .exe apunta a la URL de Railway configurada en `src/main/index.ts`.
También se puede cambiar desde la app: el campo se guarda en `localStorage`.
