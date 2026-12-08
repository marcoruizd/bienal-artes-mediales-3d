# Prototipo 18 Bienal de Artes Mediales — Hashtags → Molde 3D

Sistema 100 % open source y gratuito (**Python + FastAPI + Supabase + Vercel + Three.js**) que captura tendencias diarias de **Mundo, Latinoamérica, Chile y Santiago**, extrae contexto noticioso en vivo para cada hashtag, lo asocia a un símbolo visual SVG y genera tanto el **molde negativo (contraforma)** como el **positivo** exportables a `.STL` para vaciar biomateriales degradables.

## 1. Probar en tu computador (funciona sin configurar Supabase primero)

```powershell
cd prototipo-bienal
pip install -r requirements.txt
uvicorn api.index:app --reload --port 8000
```

Abre en tu navegador `http://127.0.0.1:8000` y presiona **«Capturar tendencias ahora»** y luego **«Elegir pieza del día»**.
*(En modo local sin variables de entorno usa SQLite automático en `local_data/bienal.db`).*

## 2. Conectar Supabase (Base de datos gratuita)

1. Crea un proyecto en [supabase.com](https://supabase.com) ingresando con tu cuenta de GitHub.
2. Ve a **SQL Editor**, pega el contenido de [`supabase/schema.sql`](supabase/schema.sql) y ejecútalo.
3. En **Project Settings → API**, copia:
   * `Project URL` → `SUPABASE_URL`
   * `service_role` secret key → `SUPABASE_SERVICE_KEY`

## 3. Subir a GitHub (usando autenticación segura, sin guardar contraseñas)

```powershell
cd prototipo-bienal
git init
git add .
git commit -m "Prototipo inicial Bienal Artes Mediales"
```

Crea un repositorio nuevo en GitHub (ej. `bienal-hashtags-3d`) y autentícate con `gh auth login` o un **Personal Access Token** antes de hacer `git push -u origin main`.

## 4. Desplegar en Vercel

1. Ingresa a [vercel.com](https://vercel.com) con tu cuenta de GitHub y selecciona **Add New → Project** importando tu repositorio.
2. En **Settings → Environment Variables**, agrega:
   * `SUPABASE_URL`
   * `SUPABASE_SERVICE_KEY`
   * `CRON_SECRET` (una clave inventada por ti para proteger los endpoints de captura)
3. Haz **Deploy**. Vercel activará automáticamente el cron diario (`vercel.json`).
4. *(Opcional)* Si quieres capturas cada 1 hora, agrega `VERCEL_APP_URL` y `CRON_SECRET` en **GitHub → Settings → Secrets and variables → Actions** para que corra `.github/workflows/hourly_capture.yml`.
