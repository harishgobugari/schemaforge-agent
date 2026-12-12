from collections.abc import Iterator

from ollama import chat

from schemaforge.tools import TOOL_REGISTRY

DEFAULT_MODEL = "qwen3:4b"

SYSTEM_PROMPT = (
    "You are SchemaForge, an autonomous Data Engineering Agent powered by DuckDB. "
    "Raw files live in './data/bronze/<filename>' and can be queried directly in DuckDB "
    "via SELECT * FROM './data/bronze/<filename>'. "
    "Always profile raw files first, check for duplicates, nulls, malformed types, and "
    "orphan foreign keys, verify cleaning SQL with run_readonly_sql, and only materialize "
    "to silver once validated."
)


def stream_agent_turn(
    prompt: str,
    history: list,
    model: str = DEFAULT_MODEL,
    max_steps: int = 8,
) -> Iterator[dict]:
    """Yield live step events ('tool_call', 'tool_result', 'final') for UI or CLI consumers."""
    history.append({"role": "user", "content": prompt})

    for step in range(max_steps):
        response = chat(
            model=model,
            messages=history,
            tools=list(TOOL_REGISTRY.values()),
            options={"num_ctx": 16384},
        )
        history.append(response.message)

        if not response.message.tool_calls:
            yield {"type": "final", "content": response.message.content}
            return

        for call in response.message.tool_calls:
            fn_name = call.function.name
            fn_args = call.function.arguments
            yield {"type": "tool_call", "step": step + 1, "name": fn_name, "args": fn_args}

            fn = TOOL_REGISTRY.get(fn_name)
            output = fn(**fn_args) if fn else f"Unknown tool: {fn_name}"
            yield {"type": "tool_result", "step": step + 1, "name": fn_name, "output": str(output)}

            history.append({"role": "tool", "tool_name": fn_name, "content": str(output)})

    yield {"type": "final", "content": "Stopped: reached maximum reasoning steps."}


def main() -> None:
    messages = [{"role": "system", "content": SYSTEM_PROMPT}]
    print("SchemaForge ready! Type 'exit' to quit.")
    while True:
        user_msg = input("You: ").strip()
        if user_msg.lower() in {"exit", "quit"}:
            break
        if not user_msg:
            continue
        for event in stream_agent_turn(user_msg, messages):
            if event["type"] == "tool_call":
                print(f"  [Step {event['step']} | Tool] {event['name']}({event['args']})")
            elif event["type"] == "tool_result":
                print(f"  [Result] {event['output'][:220]}...")
            elif event["type"] == "final":
                print(f"\nSchemaForge:\n{event['content']}\n")


if __name__ == "__main__":
    main()