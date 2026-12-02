# Asistente empresarial de U.E. Fe y Alegría

Este módulo contiene la interfaz React y la API FastAPI del asistente. FastAPI valida las
credenciales mediante la API de autenticación del portal y consulta PostgreSQL directamente
con permisos de solo lectura. El asistente está disponible para director, secretaría,
regencia, docentes y estudiantes; el acceso a estudiantes se restringe según el rol.

## Funcionalidades

- Burbuja flotante adaptable a escritorio y dispositivos móviles.
- Conversación con mensajes de usuario y asistente.
- Respuestas mediante Groq (`openai/gpt-oss-20b`).
- Respuesta local de respaldo si no existe clave o Groq no está disponible.
- Datos académicos consultados desde PostgreSQL.
- Restricción de estudiantes por rol: personal autorizado, cursos asignados o el propio estudiante.
- Inicio de sesión y verificación 2FA a través del servicio de autenticación existente.
- Consultas de notas, asistencia y observaciones respondidas localmente; no se envían los
  registros de la base de datos a Groq.
- Diseño con los colores institucionales: rojo `#FF2C2C`, rojo oscuro `#D92323`, fondo `#F4F7F2` y tipografía Roboto.
- Límites pedagógicos para rechazar consultas ajenas al rendimiento escolar.
- Respuestas limitadas a información institucional antes de llamar a Groq.

## Ejecución rápida

### 1. Configurar el backend

```powershell
cd C:\PS3\U.E.Fe-y-Alegria\AsistenteEmpresarial\backend
Copy-Item .env.example .env
py -m pip install -r requirements.txt
py -m uvicorn app:app --reload --host 127.0.0.1 --port 8001
```

Configura `PORTAL_API_URL` con la URL base de la API Django, incluyendo `/api`, y `DATABASE_URL`
con la URL PostgreSQL de solo lectura. En Render, agrega ambas como variables secretas al
servicio FastAPI; no las pongas en el frontend ni en archivos versionados. En Render deja
`DATABASE_SSLMODE=require`: Render usa certificados PostgreSQL autofirmados, y este modo exige
cifrado TLS sin intentar validarlos con una CA pública. `GROQ_API_KEY` es opcional y solo se usa
para consultas generales que no necesitan leer datos académicos.

Si FastAPI está alojado en la misma región de Render que PostgreSQL, prefiere la URL interna de
la base de datos para evitar que el tráfico pase por Internet.

Usa un usuario PostgreSQL que solo tenga permisos `SELECT` sobre las tablas/vistas necesarias.
No reutilices la URL con credenciales que se compartió en el chat: cámbiala y crea una credencial
de solo lectura antes de configurar Render.

### 2. Ejecutar el portal integrado

```powershell
npm run build
npx serve@14 -s build -l 3000
```

Configura `VITE_ASSISTANT_API_URL` en el frontend para apuntar a la URL pública del servicio
FastAPI. El usuario inicia sesión con su cuenta del portal; FastAPI valida esa sesión con Django
y aplica el alcance por rol antes de consultar la base de datos.

## Variables de entorno

- Backend FastAPI: `DATABASE_URL`, `DATABASE_SSLMODE`, `PORTAL_API_URL`,
  `ASSISTANT_ALLOWED_ORIGINS` y, opcionalmente, `GROQ_API_KEY`.
- Frontend React: `VITE_ASSISTANT_API_URL`.

La API no acepta datos de estudiantes ni permisos enviados por el navegador. Los identificadores
se obtienen de la cuenta autenticada y cada consulta SQL usa filtros de rol. La URL de la base de
datos nunca debe llevar el prefijo `VITE_`, porque las variables `VITE_*` se publican en el
JavaScript del navegador.

## Comprobación

```powershell
curl.exe http://127.0.0.1:8001/health
```

No publiques credenciales de PostgreSQL, `GROQ_API_KEY` ni tokens de sesión en el frontend ni
los incorpores al control de versiones.
