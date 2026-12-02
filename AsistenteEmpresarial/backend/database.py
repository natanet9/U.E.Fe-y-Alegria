from typing import Any


MANAGEMENT_ROLES = {"director", "secretaria", "regente"}
ALLOWED_ROLES = MANAGEMENT_ROLES | {"docente", "estudiante"}


async def load_academic_context(pool: Any, user: dict[str, Any]) -> dict[str, Any]:
    user_id = int(user["id"])
    role = str(user.get("rol") or "").strip().lower()
    ci = user.get("ci")

    async with pool.acquire() as connection, connection.transaction(readonly=True):
        student_rows = await connection.fetch(
            """
            SELECT e.id, e.nombres, e.primer_apellido, e.segundo_apellido,
                   e.ci, i.curso_id, i.gestion,
                   concat_ws(' ', g.nombre, pa.nombre) AS grado
              FROM estudiantes e
              JOIN LATERAL (
                    SELECT i.curso_id, i.gestion
                      FROM inscripciones i
                     WHERE i.estudiante_id = e.id
                       AND i.activo IS TRUE
                       AND i.estado = 'activo'
                     ORDER BY i.gestion DESC
                     LIMIT 1
              ) i ON TRUE
              JOIN cursos c ON c.id = i.curso_id
              JOIN grados g ON g.id = c.grado_id
              JOIN paralelos pa ON pa.id = c.paralelo_id
             WHERE e.estado = 'activo'
               AND (
                    $2 = ANY(ARRAY['director', 'secretaria', 'regente'])
                    OR (
                        $2 = 'docente'
                        AND EXISTS (
                            SELECT 1
                              FROM docente_asignacion da
                              JOIN docentes d ON d.id = da.docente_id
                             WHERE d.usuario_id = $1
                               AND da.curso_id = i.curso_id
                               AND da.gestion = i.gestion
                               AND da.activo IS TRUE
                        )
                    )
                    OR ($2 = 'estudiante' AND e.ci = $3)
               )
             ORDER BY e.primer_apellido, e.nombres
             LIMIT 501
            """,
            user_id,
            role,
            ci,
        )

        students = [dict(row) for row in student_rows[:500]]
        if not students:
            return {
                "rol": role,
                "usuario": user,
                "estudiantes": [],
                "todosBoletines": {},
            }

        student_ids = [student["id"] for student in students]
        grade_rows = await connection.fetch(
            """
            WITH current_enrollments AS (
                SELECT DISTINCT ON (i.estudiante_id)
                       i.estudiante_id, i.curso_id, i.gestion
                  FROM inscripciones i
                 WHERE i.estudiante_id = ANY($1::int[])
                   AND i.activo IS TRUE
                   AND i.estado = 'activo'
                 ORDER BY i.estudiante_id, i.gestion DESC
            )
            SELECT ce.estudiante_id, da.id AS asignacion_id,
                   a.id AS area_id, a.nombre AS area,
                   p.id AS periodo_id, p.nombre AS periodo,
                   v.nota_total AS nota,
                   concat_ws(' ', u.nombre, u.primer_apellido, u.segundo_apellido)
                       AS docente
              FROM current_enrollments ce
              JOIN docente_asignacion da
                ON da.curso_id = ce.curso_id
               AND da.gestion = ce.gestion
               AND da.activo IS TRUE
              JOIN areas a ON a.id = da.area_id
              JOIN periodos p ON p.gestion = ce.gestion
              LEFT JOIN v_notas_totales v
                ON v.estudiante_id = ce.estudiante_id
               AND v.docente_asignacion_id = da.id
               AND v.periodo_id = p.id
              LEFT JOIN docentes d ON d.id = da.docente_id
              LEFT JOIN usuarios u ON u.id = d.usuario_id
             ORDER BY ce.estudiante_id, a.nombre, p.fecha_inicio
            """,
            student_ids,
        )

        attendance_rows = await connection.fetch(
            """
            WITH current_enrollments AS (
                SELECT DISTINCT ON (i.estudiante_id)
                       i.estudiante_id, i.curso_id, i.gestion
                  FROM inscripciones i
                 WHERE i.estudiante_id = ANY($1::int[])
                   AND i.activo IS TRUE
                   AND i.estado = 'activo'
                 ORDER BY i.estudiante_id, i.gestion DESC
            ),
            assignment_periods AS (
                SELECT ce.estudiante_id, da.id AS asignacion_id,
                       p.id AS periodo_id, p.nombre AS periodo,
                       p.fecha_inicio, p.fecha_fin
                  FROM current_enrollments ce
                  JOIN docente_asignacion da
                    ON da.curso_id = ce.curso_id
                   AND da.gestion = ce.gestion
                   AND da.activo IS TRUE
                  JOIN periodos p ON p.gestion = ce.gestion
            )
            SELECT ap.estudiante_id, ap.periodo_id, ap.periodo,
                   COUNT(asist.id)::int AS total,
                   COUNT(asist.id) FILTER (WHERE asist.estado = 'presente')::int
                       AS presentes
              FROM assignment_periods ap
              LEFT JOIN asistencias asist
                ON asist.estudiante_id = ap.estudiante_id
               AND asist.docente_asignacion_id = ap.asignacion_id
               AND asist.fecha BETWEEN ap.fecha_inicio AND ap.fecha_fin
             GROUP BY ap.estudiante_id, ap.periodo_id, ap.periodo,
                      ap.fecha_inicio
             ORDER BY ap.estudiante_id, ap.fecha_inicio
            """,
            student_ids,
        )

        observation_rows = await connection.fetch(
            """
            WITH current_enrollments AS (
                SELECT DISTINCT ON (i.estudiante_id)
                       i.estudiante_id, i.curso_id, i.gestion
                  FROM inscripciones i
                 WHERE i.estudiante_id = ANY($1::int[])
                   AND i.activo IS TRUE
                   AND i.estado = 'activo'
                 ORDER BY i.estudiante_id, i.gestion DESC
            )
            SELECT o.estudiante_id, a.nombre AS area, p.nombre AS periodo,
                   o.observacion, o.indicador
              FROM current_enrollments ce
              JOIN docente_asignacion da
                ON da.curso_id = ce.curso_id
               AND da.gestion = ce.gestion
               AND da.activo IS TRUE
              JOIN areas a ON a.id = da.area_id
              JOIN nota_observaciones o
                ON o.estudiante_id = ce.estudiante_id
               AND o.docente_asignacion_id = da.id
              JOIN periodos p
                ON p.id = o.periodo_id
               AND p.gestion = ce.gestion
             ORDER BY ce.estudiante_id, p.fecha_inicio
            """,
            student_ids,
        )

    boletines: dict[int, dict[str, Any]] = {
        student["id"]: {"materias": [], "asistencias": [], "observaciones": []}
        for student in students
    }

    materias_por_estudiante: dict[int, dict[int, dict[str, Any]]] = {}
    periodos_por_estudiante: dict[int, dict[int, str]] = {}
    for row in grade_rows:
        student_id = row["estudiante_id"]
        periodos_por_estudiante.setdefault(student_id, {})[row["periodo_id"]] = row["periodo"]
        materias = materias_por_estudiante.setdefault(student_id, {})
        materia = materias.setdefault(
            row["area_id"],
            {
                "area": row["area"],
                "docente": row["docente"] or None,
                "notas_por_periodo": {},
            },
        )
        materia["notas_por_periodo"][str(row["periodo_id"])] = (
            float(row["nota"]) if row["nota"] is not None else None
        )

    for student in students:
        student_id = student["id"]
        periodos = periodos_por_estudiante.get(student_id, {})
        materias = []
        for materia in materias_por_estudiante.get(student_id, {}).values():
            notas = materia["notas_por_periodo"]
            valores = [notas.get(str(periodo_id)) or 0 for periodo_id in periodos]
            materias.append(
                {
                    **materia,
                    "promedio_final": round(sum(valores) / len(valores), 2)
                    if valores
                    else None,
                }
            )
        boletines[student_id]["materias"] = materias

    for row in attendance_rows:
        boletines[row["estudiante_id"]]["asistencias"].append(
            {
                "periodo": row["periodo"],
                "total": row["total"],
                "presentes": row["presentes"],
            }
        )

    for row in observation_rows:
        boletines[row["estudiante_id"]]["observaciones"].append(
            {
                "area": row["area"],
                "periodo": row["periodo"],
                "observacion": row["observacion"] or "",
                "indicador": row["indicador"],
            }
        )

    for student in students:
        student.pop("ci", None)
        student.pop("curso_id", None)
        student.pop("gestion", None)

    return {
        "rol": role,
        "usuario": user,
        "estudiantes": students,
        "todosBoletines": boletines,
        "truncado": len(student_rows) > 500,
    }
