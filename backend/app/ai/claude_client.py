"""
Cliente único para la API de Claude.

Modelos actuales (Opus 5.5 / Sonnet 5.5):
  - El razonamiento (thinking) es adaptativo y siempre está activo: NO se
    manda `thinking` ni `budget_tokens` (ambos devuelven 400).
  - NO se manda `temperature` (Opus 5.5 lo rechaza; Sonnet 5.5 rechaza
    valores no default).
  - La profundidad se controla con `output_config.effort`
    (low | medium | high | xhigh | max).
  - La respuesta puede traer bloques `thinking` / `fallback` antes del texto,
    así que el texto se junta de todos los bloques `text`.
  - Se activa el fallback del lado del servidor: si el modelo declina por
    política, la API reintenta con otro modelo dentro de la misma llamada.
"""
import anthropic
from ..core.config import settings

_client: anthropic.Anthropic = None

_FALLBACK_BETA = "server-side-fallback-2026-07-01"


def get_client() -> anthropic.Anthropic:
    global _client
    if _client is None:
        _client = anthropic.Anthropic(api_key=settings.ANTHROPIC_API_KEY)
    return _client


def _texto(response) -> str:
    """Concatena los bloques de texto de la respuesta (ignora thinking/fallback)."""
    partes = [
        block.text for block in response.content
        if getattr(block, "type", None) == "text"
    ]
    return "".join(partes)


def _usar_claude_cli() -> bool:
    if settings.AI_PROVIDER == "api":
        return False
    if settings.AI_PROVIDER != "claude_cli":
        raise RuntimeError(f"AI_PROVIDER inválido: {settings.AI_PROVIDER!r} (usar 'api' o 'claude_cli')")
    if not settings.DEBUG:
        raise RuntimeError("AI_PROVIDER=claude_cli solo está permitido en desarrollo (DEBUG=true)")
    return True


def _claude_cli_path() -> str:
    import os
    import shutil
    if settings.CLAUDE_CLI_PATH:
        return settings.CLAUDE_CLI_PATH
    # En Windows el shim de npm es un .cmd: se prefiere el .exe nativo del
    # paquete, que recibe los argumentos sin pasar por cmd.exe.
    npm_exe = os.path.join(os.environ.get("APPDATA", ""), "npm", "node_modules",
                           "@anthropic-ai", "claude-code", "bin", "claude.exe")
    if os.path.exists(npm_exe):
        return npm_exe
    encontrado = shutil.which("claude")
    if not encontrado:
        raise RuntimeError("No se encontró la CLI `claude`. Instalar con "
                           "`npm i -g @anthropic-ai/claude-code` e iniciar sesión con `claude`.")
    return encontrado


def _create_via_cli(model: str, system: str, user_message: str, effort: str):
    """
    Desarrollo local: misma interfaz que messages.create pero usando
    `claude -p`. Sin herramientas, sin MCP, sin sesión guardada y con el
    system prompt propio (reemplaza el de Claude Code). Corre en una carpeta
    temporal para no levantar ningún CLAUDE.md del proyecto.
    """
    import json
    import subprocess
    import tempfile
    from types import SimpleNamespace

    cmd = [
        _claude_cli_path(), "-p",
        "--model", model,
        "--effort", effort,
        "--output-format", "json",
        "--system-prompt", system,
        "--tools", "",
        "--strict-mcp-config",
        "--no-session-persistence",
    ]
    import os
    # Sin credenciales de API en el entorno: si no, la CLI las usa en vez
    # de la sesión del plan.
    env = {k: v for k, v in os.environ.items()
           if k not in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_BASE_URL")}
    with tempfile.TemporaryDirectory(prefix="ogsa_cli_") as cwd:
        proc = subprocess.run(cmd, input=user_message, capture_output=True, text=True,
                              encoding="utf-8", cwd=cwd, env=env, timeout=900)
    try:
        data = json.loads(proc.stdout)
    except json.JSONDecodeError:
        raise RuntimeError(f"claude -p falló (código {proc.returncode}): "
                           f"{(proc.stderr or proc.stdout)[:500]}")
    if data.get("is_error"):
        raise RuntimeError(f"claude -p devolvió error: {str(data.get('result'))[:500]}")

    usage = data.get("usage") or {}
    print(f"[CLAUDE_CLI] model={model} effort={effort} "
          f"tokens in={usage.get('input_tokens')} out={usage.get('output_tokens')}")
    return SimpleNamespace(
        content=[SimpleNamespace(type="text", text=data.get("result") or "")],
        stop_reason="end_turn",
        model=model,
        usage=SimpleNamespace(input_tokens=usage.get("input_tokens") or 0,
                              output_tokens=usage.get("output_tokens") or 0),
    )


def _transcripcion(mensajes: list) -> str:
    """Conversación como un solo texto (la CLI recibe un único mensaje)."""
    partes = []
    for m in mensajes[:-1]:
        quien = "AUDITOR" if m["role"] == "user" else "VOS (respuesta anterior)"
        partes.append(f"[{quien}]\n{m['content']}")
    previo = ("CONVERSACIÓN HASTA AHORA:\n\n" + "\n\n".join(partes) + "\n\n") if partes else ""
    return previo + "MENSAJE ACTUAL DEL AUDITOR:\n" + mensajes[-1]["content"]


def _create(model: str, system: str, user_message, max_tokens: int, effort: str):
    """user_message: texto, o lista de mensajes {role, content} (conversación)."""
    mensajes = (user_message if isinstance(user_message, list)
                else [{"role": "user", "content": user_message}])
    if _usar_claude_cli():
        return _create_via_cli(model, system, _transcripcion(mensajes), effort)
    client = get_client()
    # Piso de tokens: el razonamiento (thinking) también consume max_tokens y solo
    # se cobra lo que se usa; un tope chico deja respuestas vacías o cortadas.
    max_tokens = max(max_tokens, 16000)
    # Streaming siempre: permite max_tokens altos sin timeouts HTTP. Con effort
    # alto el modelo puede gastar miles de tokens pensando antes de responder;
    # con un tope bajo se queda sin lugar para el texto (respuesta vacía).
    with client.messages.stream(
        model=model,
        max_tokens=max_tokens,
        system=system,
        messages=mensajes,
        output_config={"effort": effort},
        extra_headers={"anthropic-beta": _FALLBACK_BETA},
        extra_body={"fallbacks": "default"},
    ) as stream:
        response = stream.get_final_message()
    if response.stop_reason == "refusal":
        raise RuntimeError(
            f"El modelo declinó la solicitud (stop_reason=refusal, model={response.model})"
        )
    if response.stop_reason == "max_tokens" and not _texto(response).strip():
        raise RuntimeError(
            f"La IA usó todo el límite de {max_tokens} tokens razonando y no llegó a responder "
            f"(model={response.model}). Volvé a intentarlo."
        )
    return response


def chat(
    system: str,
    user_message: str,
    max_tokens: int = 4096,
    model: str = None,
    effort: str = "low",
    **_ignored,
) -> str:
    """
    Llamada simple para clasificación / extracción de JSON. Effort bajo por
    default: rápido y barato. `**_ignored` absorbe parámetros viejos
    (ej. temperature) que los modelos actuales ya no aceptan.
    """
    response = _create(model or settings.CLAUDE_MODEL, system, user_message,
                       max_tokens, effort)
    return _texto(response)


def chat_conversacion(system: str, mensajes: list, max_tokens: int = 8000,
                      effort: str = "medium") -> str:
    """
    Conversación de varios turnos con el modelo principal (chat del auditor).
    mensajes: [{"role": "user"|"assistant", "content": str}, ...], termina en user.
    """
    response = _create(settings.CLAUDE_MODEL, system, mensajes, max_tokens, effort)
    return _texto(response)


def chat_with_thinking(
    system: str,
    user_message: str,
    max_tokens: int = 8192,
    **_ignored,
) -> str:
    """Casos difíciles: mismo modelo principal con effort alto."""
    response = _create(settings.CLAUDE_MODEL, system, user_message, max_tokens, "high")
    return _texto(response)


def chat_opus(
    system: str,
    user_message: str,
    max_tokens: int = 64000,
    **_ignored,
) -> dict:
    """
    Análisis profundo para el botón "Revisar con IA": modelo principal con
    effort alto. Devuelve texto + tokens + costo estimado.
    """
    response = _create(settings.CLAUDE_MODEL, system, user_message, max_tokens, "high")

    usage = response.usage
    in_tokens = getattr(usage, "input_tokens", 0) or 0
    out_tokens = getattr(usage, "output_tokens", 0) or 0
    costo_est = (in_tokens * settings.CLAUDE_PRICE_IN_PER_M / 1_000_000) + \
                (out_tokens * settings.CLAUDE_PRICE_OUT_PER_M / 1_000_000)
    print(f"[OPUS] model={response.model} tokens in={in_tokens} out={out_tokens} "
          f"costo_est=${costo_est:.4f}")

    return {
        "text": _texto(response),
        "input_tokens": in_tokens,
        "output_tokens": out_tokens,
        "model": response.model,
        "costo_usd_estimado": round(costo_est, 4),
    }
