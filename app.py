import os
import re
from dotenv import load_dotenv
from flask import Flask, request, jsonify, send_from_directory
from azure.identity import InteractiveBrowserCredential
from azure.ai.projects import AIProjectClient
import mysql.connector
from mysql.connector import Error

load_dotenv()

app = Flask(__name__, static_folder="static")

DEFAULT_AGENT = os.environ.get("AGENT_MODE", "agente1")

# Memoria aislada por agente (conserva el último ID de respuesta para mantener contexto)
conversation_state = {
    "agente1": {"last_response_id": None, "history": []},
    "agente2": {"last_response_id": None, "history": []},
}

PROJECT_ENDPOINT = (
    os.environ.get("PROJECT_ENDPOINT")
    or os.environ.get("FOUNDRY_PROJECT_ENDPOINT")
    or ""
)

AGENT_NAMES = {
    "agente1": (
        os.environ.get("AGENTE1_NAME")
        or os.environ.get("AGENTE1_ID")
        or os.environ.get("AGENT_1_NAME")
        or "agente1RRHH"
    ),
    "agente2": (
        os.environ.get("AGENTE2_NAME")
        or os.environ.get("AGENTE2_ID")
        or os.environ.get("AGENT_2_NAME")
        or "agente2SoporteTec"
    ),
}

DB_CONFIG = {
    "host": os.environ.get("DB_HOST", "127.0.0.1"),
    "port": int(os.environ.get("DB_PORT", "3307")),
    "user": os.environ.get("DB_USER", "root"),
    "password": os.environ.get("DB_PASSWORD", ""),
    "database": os.environ.get("DB_NAME", "esparta_admision_db"),
    "connection_timeout": 5,
}

_credential = None
_project_client = None


def get_project_client() -> AIProjectClient:
    global _credential, _project_client
    if _project_client is None:
        if not PROJECT_ENDPOINT:
            raise RuntimeError("Falta PROJECT_ENDPOINT o FOUNDRY_PROJECT_ENDPOINT en el archivo .env")
        _credential = InteractiveBrowserCredential()
        _project_client = AIProjectClient(
            endpoint=PROJECT_ENDPOINT,
            credential=_credential,
        )
    return _project_client


def query_dynamic_db(user_message: str) -> dict:
    """
    Consulta parametrizada de SOLO LECTURA (SELECT) sobre esparta_admision_db.
    """
    msg_lower = user_message.lower()
    code_match = re.search(r"\besp-\d{4}-\d+\b", msg_lower)

    dynamic_keywords = [
        "vacante", "vacantes", "cupo", "cupos", "disponible", "disponibles",
        "convocatoria", "turno", "expediente", "postulante", "estado de",
        "ejército", "ejercito", "marina", "fap", "pnp", "esofa", "citen", "ete", "eestp"
    ]
    if not code_match and not any(k in msg_lower for k in dynamic_keywords):
        return {"used": False}

    conn = None
    cursor = None
    try:
        conn = mysql.connector.connect(**DB_CONFIG)
        cursor = conn.cursor(dictionary=True)

        if code_match:
            codigo = code_match.group(0).upper()
            sql = """
                SELECT codigo_postulante, nombre_completo, escuela_objetivo,
                       estado_expediente, requisito_pendiente, fecha_actualizacion
                FROM postulantes_estado
                WHERE codigo_postulante = %s
            """
            cursor.execute(sql, (codigo,))
            rows = cursor.fetchall()
            return {"used": True, "available": True, "source": "postulantes_estado", "rows": rows}

        school_terms = [
            "ejército", "ejercito", "marina", "fap", "pnp",
            "esofa", "citen", "ete", "eestp", "oficiales", "suboficiales"
        ]
        matched_term = next((t for t in school_terms if t in msg_lower), None)

        if matched_term:
            norm_term = "ejército" if matched_term == "ejercito" else matched_term
            sql = """
                SELECT escuela_rama, sede, turno, cupos_totales, cupos_disponibles,
                       fecha_inicio_evaluacion, estado_convocatoria
                FROM convocatorias_vacantes
                WHERE LOWER(escuela_rama) LIKE %s
            """
            cursor.execute(sql, (f"%{norm_term}%",))
        else:
            sql = """
                SELECT escuela_rama, sede, turno, cupos_totales, cupos_disponibles,
                       fecha_inicio_evaluacion, estado_convocatoria
                FROM convocatorias_vacantes
                ORDER BY id_vacante ASC
                LIMIT 10
            """
            cursor.execute(sql)

        rows = cursor.fetchall()
        return {"used": True, "available": True, "source": "convocatorias_vacantes", "rows": rows}

    except Error:
        app.logger.exception("Error de conexión o consulta en MySQL")
        return {"used": True, "available": False, "rows": []}
    finally:
        if cursor is not None:
            cursor.close()
        if conn is not None and conn.is_connected():
            conn.close()


def send_to_foundry_agent(agent_key: str, user_message: str) -> str:
    if agent_key not in AGENT_NAMES:
        raise ValueError(f"Agente no válido: {agent_key}")

    agent_name = AGENT_NAMES[agent_key]
    effective_input = user_message

    if agent_key == "agente1":
        db_result = query_dynamic_db(user_message)
        if db_result.get("used"):
            if not db_result.get("available"):
                return (
                    "La base de datos de admisión y vacantes no está disponible en este momento. "
                    "Por seguridad, no puedo mostrar ni estimar cupos o estados actualizados hasta que se restablezca la conexión."
                )
            rows = db_result.get("rows") or []
            if not rows:
                return "No se encontraron registros en la base de datos de admisión para esa consulta."

            formatted_rows = "\n".join(str(r) for r in rows)
            effective_input = (
                f"Consulta del usuario: {user_message}\n\n"
                f"[DATOS OFICIALES EN TIEMPO REAL DESDE BASE DE DATOS - SOLO LECTURA]\n"
                f"{formatted_rows}\n"
                f"Responde usando exactamente estos datos actualizados sin inventar valores adicionales."
            )

    project_client = get_project_client()
    openai_client = project_client.get_openai_client()
    state = conversation_state[agent_key]

    kwargs = {
        "input": effective_input,
        "extra_body": {
            "agent_reference": {
                "name": agent_name,
                "type": "agent_reference",
            }
        },
    }
    if state["last_response_id"]:
        kwargs["previous_response_id"] = state["last_response_id"]

    response = openai_client.responses.create(**kwargs)
    state["last_response_id"] = getattr(response, "id", None)

    return getattr(response, "output_text", None) or "Sin respuesta"


@app.route("/")
def index():
    return send_from_directory("static", "index.html")


@app.route("/rrhh")
def rrhh_view():
    return send_from_directory("static", "rrhh.html")


@app.route("/soporte")
def soporte_view():
    return send_from_directory("static", "soporte.html")


@app.route("/api/chat", methods=["POST"])
def api_chat():
    data = request.get_json(silent=True) or {}
    agent = data.get("agent") or DEFAULT_AGENT
    message = (data.get("message") or "").strip()

    if agent not in AGENT_NAMES:
        return jsonify({"error": "Agente no válido"}), 400

    if not message:
        return jsonify({"error": "El mensaje no puede estar vacío."}), 400

    try:
        reply = send_to_foundry_agent(agent, message)
        conversation_state[agent]["history"].append({"role": "user", "text": message})
        conversation_state[agent]["history"].append({"role": "bot", "text": reply})
        return jsonify({"reply": reply})
    except Exception as exc:
        app.logger.exception("Error al consultar Foundry")
        return jsonify({"error": str(exc)}), 500


@app.route("/api/reset", methods=["POST"])
def api_reset():
    data = request.get_json(silent=True) or {}
    agent = data.get("agent") or DEFAULT_AGENT

    if agent in conversation_state:
        conversation_state[agent] = {"last_response_id": None, "history": []}

    return jsonify({"ok": True, "agent": agent})


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    app.run(host="127.0.0.1", port=port, debug=True)