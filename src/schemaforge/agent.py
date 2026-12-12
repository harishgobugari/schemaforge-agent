import inspect
import json
import os
import time
from collections.abc import Callable, Iterator

from dotenv import load_dotenv
from groq import APIError, Groq, RateLimitError

from schemaforge.tools import TOOL_REGISTRY

load_dotenv()

# Active Groq free-tier models with tool calling:
# "openai/gpt-oss-120b" (best SQL/reasoning) or "openai/gpt-oss-20b" (faster, higher headroom)
DEFAULT_MODEL = "openai/gpt-oss-120b"

SYSTEM_PROMPT = (
    "You are SchemaForge, an autonomous Data Engineering Agent powered by DuckDB. "
    "Raw files live in './data/bronze/<filename>' and can be queried directly in DuckDB "
    "via SELECT * FROM './data/bronze/<filename>'. "
    "Keep queries concise (use LIMIT 10 for previews). Profile raw files first, check for "
    "duplicates, nulls, malformed types, and orphan foreign keys, verify cleaning SQL with "
    "run_readonly_sql, materialize to silver once validated, and return a concise summary."
)

_TYPE_MAP = {int: "integer", float: "number", bool: "boolean", list: "array"}


def _function_to_tool_schema(fn: Callable) -> dict:
    """Convert a typed Python function into an OpenAI/Groq JSON tool schema."""
    sig = inspect.signature(fn)
    properties: dict[str, dict[str, str]] = {}
    required: list[str] = []

    for param_name, param in sig.parameters.items():
        json_type = _TYPE_MAP.get(param.annotation, "string")
        properties[param_name] = {
            "type": json_type,
            "description": f"Parameter '{param_name}' ({json_type})",
        }
        if param.default is inspect.Parameter.empty:
            required.append(param_name)

    return {
        "type": "function",
        "function": {
            "name": fn.__name__,
            "description": inspect.cleandoc(fn.__doc__ or fn.__name__),
            "parameters": {
                "type": "object",
                "properties": properties,
                "required": required,
            },
        },
    }


GROQ_TOOLS = [_function_to_tool_schema(fn) for fn in TOOL_REGISTRY.values()]


def _call_groq_with_retry(client: Groq, **kwargs):
    """Retry once automatically if Groq hits a short per-minute token/request limit (429)."""
    for attempt in range(2):
        try:
            return client.chat.completions.create(**kwargs)
        except RateLimitError:
            if attempt == 0:
                time.sleep(8)
                continue
            raise


def stream_agent_turn(
    prompt: str,
    history: list[dict],
    model: str = DEFAULT_MODEL,
    max_steps: int = 10,
    api_key: str | None = None,
) -> Iterator[dict]:
    """Yield live step events ('tool_call', 'tool_result', 'final') using Groq."""
    resolved_key = api_key or os.environ.get("GROQ_API_KEY")
    if not resolved_key:
        yield {
            "type": "final",
            "content": "Error: GROQ_API_KEY is missing. Add it to your `.env` file or export it in your terminal.",
        }
        return

    client = Groq(api_key=resolved_key)
    history.append({"role": "user", "content": prompt})

    try:
        for step in range(max_steps):
            response = _call_groq_with_retry(
                client,
                model=model,
                messages=history,
                tools=GROQ_TOOLS,
                tool_choice="auto",
                temperature=0.1,
            )
            msg = response.choices[0].message

            assistant_record: dict = {"role": "assistant", "content": msg.content or ""}
            if msg.tool_calls:
                assistant_record["tool_calls"] = [
                    {
                        "id": tc.id,
                        "type": "function",
                        "function": {
                            "name": tc.function.name,
                            "arguments": tc.function.arguments,
                        },
                    }
                    for tc in msg.tool_calls
                ]
            history.append(assistant_record)

            if not msg.tool_calls:
                yield {"type": "final", "content": msg.content or ""}
                return

            for tc in msg.tool_calls:
                fn_name = tc.function.name
                fn_args = json.loads(tc.function.arguments or "{}")
                yield {"type": "tool_call", "step": step + 1, "name": fn_name, "args": fn_args}

                fn = TOOL_REGISTRY.get(fn_name)
                raw_output = str(fn(**fn_args)) if fn else f"Unknown tool: {fn_name}"
                # Cap tool output length to stay well under Groq free-tier TPM limits
                trimmed_output = raw_output[:3000]
                yield {"type": "tool_result", "step": step + 1, "name": fn_name, "output": trimmed_output}

                history.append(
                    {
                        "role": "tool",
                        "tool_call_id": tc.id,
                        "name": fn_name,
                        "content": trimmed_output,
                    }
                )

        final_response = _call_groq_with_retry(
            client,
            model=model,
            messages=history,
            tools=GROQ_TOOLS,
            tool_choice="none",
            temperature=0.1,
        )
        final_text = final_response.choices[0].message.content or "Completed analysis steps."
        history.append({"role": "assistant", "content": final_text})
        yield {"type": "final", "content": final_text}

    except RateLimitError as exc:
        yield {
            "type": "final",
            "content": f"Groq rate limit hit (`429`). Wait ~30 seconds or switch to `openai/gpt-oss-20b` in the sidebar.\n\nDetails: `{exc}`",
        }
    except APIError as exc:
        yield {
            "type": "final",
            "content": f"Groq API error (`{exc.status_code}`): `{exc.message}`",
        }