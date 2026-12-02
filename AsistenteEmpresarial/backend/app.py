import logging
import os
import ssl
from contextlib import asynccontextmanager
from typing import Any, Literal
from urllib.parse import urlparse

import asyncpg
import httpx
from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, ConfigDict, Field
from dotenv import load_dotenv

from database import ALLOWED_ROLES, MANAGEMENT_ROLES, load_academic_context

load_dotenv()


GROQ_API_URL = "https://api.groq.com/openai/v1/chat/completions"
GROQ_MODEL = "openai/gpt-oss-20b"
logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(application: FastAPI):
    database_url = os.getenv("DATABASE_URL", "").strip()
    application.state.db_pool = None
    if database_url:
        sslmode = os.getenv("DATABASE_SSLMODE", "require").strip().lower()
        if sslmode not in {"require", "disable"}:
            raise RuntimeError("DATABASE_SSLMODE debe ser 'require' o 'disable'.")
        ssl_context = ssl.create_default_context() if sslmode == "require" else None
        application.state.db_pool = await asyncpg.create_pool(
            dsn=database_url,
            min_size=1,
            max_size=5,
            ssl=ssl_context,
            command_timeout=15,
        )
    yield
    if application.state.db_pool is not None:
        await application.state.db_pool.close()

app = FastAPI(
    title="Asistente Empresarial - U.E. Fe y Alegria",
    version="1.0.0",
    lifespan=lifespan,
)

allowed_origins = [
    origin.strip()
    for origin in os.getenv(
        "ASSISTANT_ALLOWED_ORIGINS",
        "http://localhost:3000,http://127.0.0.1:3000",
    ).split(",")
    if origin.strip()
]

app.add_middleware(
    CORSMiddleware,
    allow_origins=allowed_origins,
    allow_credentials=True,
    allow_methods=["GET", "POST"],
    allow_headers=["Content-Type", "Authorization"],
)


class ChatRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    question: str = Field(min_length=1, max_length=2000)


class ChatResponse(BaseModel):
    answer: str
    source: Literal["database", "groq", "local", "fallback_local"]
    model: str | None = None


class LoginRequest(BaseModel):
    username: str = Field(min_length=1, max_length=254)
    password: str = Field(min_length=1, max_length=256)


class OtpRequest(BaseModel):
    otp_token: str = Field(min_length=1, max_length=512)
    code: str = Field(min_length=1, max_length=32)


def build_system_prompt() -> str:
    return (
        "Eres el asistente virtual oficial de la Unidad Educativa Fe y Alegría. "
        "Responde únicamente sobre esta institución y su portal escolar. No inventes "
        "información académica ni afirmes haber consultado datos personales.\n"
        "Responde siempre en español, de forma breve: máximo 2 oraciones cortas. "
        "Si una consulta no pertenece a la institución o al desempeño escolar, responde "
        "exactamente: \"Solo puedo ayudar con información de la U.E. Fe y Alegría y del portal.\".\n\n"
        "Modo: solo lectura e información. No permitas editar, eliminar, crear ni modificar datos.\n"
        "No recibes datos privados de estudiantes. Para consultas de notas, asistencia "
        "u observaciones, responde que solo puedes dar esos datos desde la consulta autenticada."
    )


def local_answer(question: str, context: dict[str, Any]) -> str:
    question_lower = question.lower()
    students = context.get("estudiantes") or []
    boletines = context.get("todosBoletines") or {}
    role = context.get("rol") or ""

    if "cuánt" in question_lower or "cuant" in question_lower:
        if "estudiante" in question_lower:
            alcance = "registrados" if role in MANAGEMENT_ROLES else "asignados a tu cuenta"
            return f"Tienes acceso a {len(students)} estudiantes {alcance}."

    allowed_terms = (
        "hola", "buen", "portal", "fe", "alegría", "alegria", "escuela",
        "colegio", "institución", "institucion", "inscrip", "matricul",
        "horario", "calendario", "calificacion", "calificación", "nota",
        "promedio", "asistencia", "falta", "estudi", "riesgo", "reprob",
        "boletin", "boletín", "hijo", "hija", "estudiante", "tutor",
        "padre", "madre", "rendimiento", "secretaria", "secretaría",
        "observacion", "observación", "comentario",
        "login", "sesion", "sesión", "contraseña", "contrasena",
    )
    if not any(term in question_lower for term in allowed_terms):
        return "Solo puedo ayudar con información de la U.E. Fe y Alegría y del portal."

    if any(word in question_lower for word in ("hola", "buen dia", "buenas")):
        return "Hola. Soy el asistente de Fe y Alegría y puedo orientarte sobre el portal y la información escolar."

    if any(word in question_lower for word in ("portal", "informacion general", "información general", "servicios", "institucion", "institución")):
        return "El portal de la U.E. Fe y Alegría reúne servicios académicos y administrativos, como calificaciones, asistencia, horarios, inscripciones y reportes. La información personal de estudiantes se consulta después de iniciar sesión."

    if "inscrip" in question_lower or "matricul" in question_lower:
        return "El portal incluye opciones de inscripción y reinscripción. Para conocer requisitos, fechas y documentación vigente, consulta directamente con Secretaría de la U.E. Fe y Alegría."

    if "horario" in question_lower or "calendario" in question_lower:
        return "El portal dispone de información de horarios escolares. Inicia sesión para consultar la información disponible para tu cuenta; para fechas institucionales vigentes, confirma con la escuela."

    if "riesgo" in question_lower or "reprob" in question_lower:
        risk_names: list[str] = []
        for student in students:
            student_id = student.get("id")
            boletin = boletines.get(student_id) or boletines.get(str(student_id)) or {}
            materias = boletin.get("materias") or []
            risk_count = sum(
                1
                for materia in materias
                if materia.get("promedio_final") is not None
                and float(materia["promedio_final"]) < 51
            )
            if risk_count:
                name = str(student.get("nombres") or "Estudiante").strip()
                risk_names.append(f"{name}: {risk_count} materia(s)")
        if risk_names:
            return "Materias en riesgo detectadas: " + "; ".join(risk_names) + ". Coordina con el docente un plan de recuperación."
        if not any((context.get("todosBoletines") or {}).get(s["id"], {}).get("materias") for s in students):
            return "No hay calificaciones disponibles en los boletines consultados."
        return "No se encontraron materias con promedio menor a 51 puntos en los boletines consultados."

    if any(term in question_lower for term in ("nota", "calificacion", "calificación")):
        requested = [
            student for student in students
            if any(
                len(part) > 2 and part in question_lower
                for part in (
                    str(student.get("nombres") or "").lower().split()
                    + str(student.get("primer_apellido") or "").lower().split()
                    + str(student.get("segundo_apellido") or "").lower().split()
                )
            )
        ] or students
        subjects = (
            "matematica", "matemática", "lenguaje", "comunicacion", "comunicación",
            "ciencias", "sociales", "fisica", "física", "quimica", "química",
            "biologia", "biología", "artes", "musica", "música", "ingles", "inglés",
        )
        subject = next((term for term in subjects if term in question_lower), None)
        details = []
        for student in requested:
            boletin = boletines.get(student["id"], {})
            materias = boletin.get("materias") or []
            if subject:
                materias = [m for m in materias if subject in m.get("area", "").lower()]
            for materia in materias:
                nota = materia.get("promedio_final")
                if nota is not None:
                    details.append(
                        f"{student.get('nombres')} {student.get('primer_apellido', '')}, "
                        f"{materia.get('area')}: {float(nota):.2f} puntos"
                    )
        return (
            "Calificaciones consultadas: " + "; ".join(details[:20]) + "."
            if details
            else "No encontré calificaciones disponibles para esa consulta."
        )

    if "mis hijos" in question_lower or ("hijos" in question_lower and "cómo" in question_lower):
        summaries: list[str] = []
        for student in students:
            student_id = student.get("id")
            boletin = boletines.get(student_id) or boletines.get(str(student_id)) or {}
            materias = boletin.get("materias") or []
            notes = [
                float(materia["promedio_final"])
                for materia in materias
                if materia.get("promedio_final") is not None
            ]
            name = str(student.get("nombres") or "Estudiante").strip()
            if notes:
                average = sum(notes) / len(notes)
                risk_count = sum(note < 51 for note in notes)
                summaries.append(
                    f"{name}: promedio {average:.2f}, "
                    f"{risk_count} materia(s) en riesgo"
                )
            else:
                summaries.append(f"{name}: notas aún no disponibles")
        if summaries:
            return "Estado de los hijos: " + "; ".join(summaries) + "."

    if "promedio" in question_lower:
        requested = [
            student for student in students
            if any(
                len(part) > 2 and part in question_lower
                for part in (
                    str(student.get("nombres") or "").lower().split()
                    + str(student.get("primer_apellido") or "").lower().split()
                )
            )
        ]
        students_to_report = requested or students
        summaries = []
        for student in students_to_report:
            student_id = student.get("id")
            boletin = (
                boletines.get(student_id)
                or boletines.get(str(student_id))
                or {}
            )
            materias = boletin.get("materias") or []
            notas = [float(m["promedio_final"]) for m in materias if m.get("promedio_final") is not None]
            if notas:
                promedio = sum(notas) / len(notas)
                summaries.append(
                    f"{student.get('nombres', 'El estudiante')} "
                    f"{student.get('primer_apellido', '')}: {promedio:.2f} puntos"
                )
        return (
            "Promedios consultados: " + "; ".join(summaries) + "."
            if summaries
            else "No hay calificaciones disponibles para calcular el promedio."
        )

    if "asistencia" in question_lower or "faltas" in question_lower:
        requested = [
            student for student in students
            if any(
                len(part) > 2 and part in question_lower
                for part in (
                    str(student.get("nombres") or "").lower().split()
                    + str(student.get("primer_apellido") or "").lower().split()
                )
            )
        ]
        summaries = []
        for student in requested or students:
            boletin = boletines.get(student["id"], {})
            asistencias = boletin.get("asistencias") or []
            total = sum(item.get("total", 0) for item in asistencias)
            presentes = sum(item.get("presentes", 0) for item in asistencias)
            resumen = (
                f"{student.get('nombres', 'Estudiante')} "
                f"{student.get('primer_apellido', '')}: {max(total - presentes, 0)} faltas "
                f"de {total} clases registradas"
            )
            summaries.append(resumen)
        return (
            "Asistencia consultada: " + "; ".join(summaries) + "."
            if summaries
            else "No hay datos de asistencia disponibles para los estudiantes autorizados."
        )

    if "observacion" in question_lower or "comentario" in question_lower:
        observations = []
        for student in students:
            boletin = boletines.get(student["id"], {})
            for observation in boletin.get("observaciones") or []:
                text = observation.get("observacion")
                if text:
                    observations.append(
                        f"{student.get('nombres')} ({observation.get('area')}): {text}"
                    )
        return (
            "Observaciones registradas: " + "; ".join(observations[:10]) + "."
            if observations
            else "No hay observaciones registradas en los boletines consultados."
        )

    if "estudi" in question_lower or "ayudar" in question_lower:
        return "Te recomiendo una rutina breve y constante: revisar las materias pendientes, reservar una hora diaria, separar descansos y contactar al docente ante dudas."

    return "Puedo ayudarte con notas, promedio, materias en riesgo, asistencia y consejos de estudio. ¿Qué información necesitas?"


def is_institution_question(question: str) -> bool:
    question_lower = question.lower()
    allowed_terms = (
        "hola", "buen", "portal", "fe", "alegría", "alegria", "escuela",
        "colegio", "institución", "institucion", "inscrip", "matricul",
        "horario", "calendario", "calificacion", "calificación", "nota",
        "promedio", "asistencia", "falta", "estudi", "riesgo", "reprob",
        "boletin", "boletín", "hijo", "hija", "estudiante", "tutor",
        "padre", "madre", "rendimiento", "secretaria", "secretaría",
        "login", "sesion", "sesión", "contraseña", "contrasena",
    )
    return any(term in question_lower for term in allowed_terms)


@app.get("/health")
def health() -> dict[str, str]:
    return {
        "status": "ok",
        "service": "Asistente Empresarial",
        "database": "connected" if getattr(app.state, "db_pool", None) else "not_configured",
    }


def _portal_api_url() -> str:
    base_url = os.getenv("PORTAL_API_URL", "").strip().rstrip("/")
    if not base_url:
        raise HTTPException(
            status_code=503,
            detail="PORTAL_API_URL no está configurado en el backend.",
        )
    parsed_url = urlparse(base_url)
    if parsed_url.scheme != "https" and parsed_url.hostname not in {"localhost", "127.0.0.1"}:
        raise HTTPException(
            status_code=503,
            detail="PORTAL_API_URL debe usar HTTPS fuera del entorno local.",
        )
    return base_url


async def _portal_request(
    method: str,
    endpoint: str,
    *,
    payload: dict[str, str] | None = None,
    token: str | None = None,
) -> dict[str, Any]:
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    try:
        async with httpx.AsyncClient(timeout=15) as client:
            response = await client.request(
                method,
                f"{_portal_api_url()}/{endpoint.lstrip('/')}",
                json=payload,
                headers=headers,
            )
    except httpx.TimeoutException as error:
        raise HTTPException(status_code=503, detail="El servicio de autenticación no responde.") from error
    except httpx.HTTPError as error:
        raise HTTPException(status_code=503, detail="No fue posible validar la cuenta del portal.") from error

    if response.status_code in {401, 403, 429}:
        if response.status_code == 401:
            detail = "Credenciales inválidas o sesión expirada."
        elif response.status_code == 429:
            detail = "Demasiados intentos. Espera un momento y vuelve a intentarlo."
        else:
            detail = "No tienes permiso para usar el asistente."
        raise HTTPException(status_code=response.status_code, detail=detail)
    if response.status_code >= 400:
        raise HTTPException(status_code=502, detail="El servicio de autenticación devolvió un error.")
    try:
        data = response.json()
    except ValueError as error:
        raise HTTPException(status_code=502, detail="El servicio de autenticación devolvió una respuesta inválida.") from error
    if not isinstance(data, dict):
        raise HTTPException(status_code=502, detail="El servicio de autenticación devolvió una respuesta inválida.")
    return data


async def _authenticated_user(token: str) -> dict[str, Any]:
    data = await _portal_request("GET", "auth/me/", token=token)
    user = data.get("usuario")
    if not isinstance(user, dict) or not user.get("id"):
        raise HTTPException(status_code=401, detail="La sesión no es válida.")
    role = str(user.get("rol") or "").strip().lower()
    if role not in ALLOWED_ROLES:
        raise HTTPException(status_code=403, detail="Este rol no puede usar el asistente.")
    if user.get("debe_cambiar_password"):
        raise HTTPException(status_code=403, detail="Cambia tu contraseña antes de usar el asistente.")
    return user


@app.post("/api/auth/login")
async def login(payload: LoginRequest) -> dict[str, Any]:
    data = await _portal_request(
        "POST",
        "auth/login/",
        payload={"email": payload.username, "password": payload.password},
    )
    if data.get("requires_otp"):
        return {
            "requires_otp": True,
            "otp_token": data.get("otp_token"),
            "metodo": data.get("metodo"),
            "destinatario": data.get("destinatario"),
        }
    token = data.get("token")
    if not isinstance(token, str) or not token:
        raise HTTPException(status_code=502, detail="El portal no emitió una sesión válida.")
    user = await _authenticated_user(token)
    return {"token": token, "usuario": user}


@app.post("/api/auth/verify-otp")
async def verify_otp(payload: OtpRequest) -> dict[str, Any]:
    data = await _portal_request(
        "POST",
        "auth/verify-otp/",
        payload={"otp_token": payload.otp_token, "codigo": payload.code},
    )
    token = data.get("token")
    if not isinstance(token, str) or not token:
        raise HTTPException(status_code=502, detail="El portal no emitió una sesión válida.")
    user = await _authenticated_user(token)
    return {"token": token, "usuario": user}


@app.post("/api/auth/logout")
async def logout(authorization: str | None = Header(default=None)) -> dict[str, str]:
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="La sesión no es válida.")
    await _portal_request("POST", "auth/logout/", token=authorization[7:].strip())
    return {"message": "Sesión cerrada."}


@app.post("/api/chat", response_model=ChatResponse)
async def chat(
    payload: ChatRequest,
    request: Request,
    authorization: str | None = Header(default=None),
) -> ChatResponse:
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Debes iniciar sesión para usar el asistente.")
    user = await _authenticated_user(authorization[7:].strip())
    question = payload.question.strip()
    if not is_institution_question(question):
        return ChatResponse(
            answer="Solo puedo ayudar con información de la U.E. Fe y Alegría y del portal.",
            source="local",
        )

    pool = getattr(request.app.state, "db_pool", None)
    if pool is None:
        raise HTTPException(
            status_code=503,
            detail="La conexión PostgreSQL no está configurada en el backend.",
        )

    try:
        context = await load_academic_context(pool, user)
    except asyncpg.PostgresError as error:
        logger.exception("No se pudieron consultar los datos académicos.")
        raise HTTPException(status_code=503, detail="No fue posible consultar los datos académicos.") from error

    question_lower = question.lower()
    local_topics = (
        "cuánt", "cuant", "promedio", "riesgo", "reprob", "nota",
        "calificacion", "calificación", "mis hijos", "asistencia",
        "falta", "observacion", "observación", "comentario",
        "estudiante", "alumno", "boletin", "boletín",
        "hijo", "hija", "inscrip", "matricul", "tutor", "docente",
        "secretaria", "secretaría", "contraseña", "login",
    )
    mentions_student = any(
        len(part) > 2 and part in question_lower
        for student in context["estudiantes"]
        for part in (
            str(student.get("nombres") or "").lower().split()
            + str(student.get("primer_apellido") or "").lower().split()
            + str(student.get("segundo_apellido") or "").lower().split()
        )
    )
    if (
        any(topic in question_lower for topic in local_topics)
        or mentions_student
        or any(character.isdigit() for character in question)
        or "@" in question
    ):
        return ChatResponse(
            answer=local_answer(question, context),
            source="database",
        )

    api_key = os.getenv("GROQ_API_KEY", "").strip()
    if not api_key:
        return ChatResponse(answer=local_answer(question, context), source="local")

    messages = [
        {"role": "system", "content": build_system_prompt()},
        {"role": "user", "content": question},
    ]

    try:
        async with httpx.AsyncClient(timeout=30) as client:
            response = await client.post(
                GROQ_API_URL,
                headers={
                    "Authorization": f"Bearer {api_key}",
                    "Content-Type": "application/json",
                },
                json={
                    "model": GROQ_MODEL,
                    "messages": messages,
                    "temperature": 0.3,
                    "max_tokens": 900,
                    "top_p": 0.8,
                },
            )
        if response.status_code >= 400:
            return ChatResponse(
                answer=local_answer(question, context),
                source="fallback_local",
            )
        data = response.json()
        answer = data.get("choices", [{}])[0].get("message", {}).get("content")
        if not answer:
            raise HTTPException(status_code=502, detail="Groq devolvió una respuesta vacía.")
        return ChatResponse(answer=answer, source="groq", model=GROQ_MODEL)
    except httpx.HTTPError as error:
        logger.exception("Error al consultar Groq.")
        return ChatResponse(
            answer=local_answer(question, context),
            source="fallback_local",
        )
