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


def _create(model: str, system: str, user_message: str, max_tokens: int, effort: str):
    client = get_client()
    response = client.messages.create(
        model=model,
        max_tokens=max_tokens,
        system=system,
        messages=[{"role": "user", "content": user_message}],
        output_config={"effort": effort},
        extra_headers={"anthropic-beta": _FALLBACK_BETA},
        extra_body={"fallbacks": "default"},
    )
    if response.stop_reason == "refusal":
        raise RuntimeError(
            f"El modelo declinó la solicitud (stop_reason=refusal, model={response.model})"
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
    max_tokens: int = 16384,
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
