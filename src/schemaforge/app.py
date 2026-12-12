import duckdb
import streamlit as st

from schemaforge.agent import DEFAULT_MODEL, SYSTEM_PROMPT, stream_agent_turn
from schemaforge.guardrails import BRONZE_DIR, SILVER_DIR

st.set_page_config(page_title="SchemaForge DE Agent", layout="wide")
st.title("SchemaForge — Autonomous Data Engineering Agent")

BRONZE_DIR.mkdir(parents=True, exist_ok=True)
SILVER_DIR.mkdir(parents=True, exist_ok=True)

# Initialize session state
if "messages" not in st.session_state:
    st.session_state.messages = [{"role": "system", "content": SYSTEM_PROMPT}]
if "ui_chat" not in st.session_state:
    st.session_state.ui_chat = []

# --- SIDEBAR: File Upload & Silver Table Preview ---
with st.sidebar:
    st.header("Data Lakehouse Explorer")
    model_name = st.text_input("Ollama Model", value=DEFAULT_MODEL)

    uploaded = st.file_uploader("Upload Raw File to Bronze", type=["csv", "parquet"])
    if uploaded:
        dest = BRONZE_DIR / uploaded.name
        dest.write_bytes(uploaded.getvalue())
        st.success(f"Saved {uploaded.name} to Bronze")

    st.subheader("Bronze Files (Raw)")
    bronze_files = sorted(f.name for f in BRONZE_DIR.iterdir() if f.suffix in {".csv", ".parquet"})
    st.write(bronze_files or "Empty")

    st.subheader("Silver Tables (Curated)")
    silver_files = sorted(f.name for f in SILVER_DIR.iterdir() if f.suffix == ".parquet")
    if silver_files:
        selected = st.selectbox("Preview Silver Parquet", silver_files)
        if selected:
            df = duckdb.sql(f"SELECT * FROM '{SILVER_DIR / selected}' LIMIT 100").df()
            st.dataframe(df, use_container_width=True)
    else:
        st.write("No Silver tables materialized yet.")

# --- MAIN PANEL: Chat & Live Agent Execution Trace ---
for entry in st.session_state.ui_chat:
    with st.chat_message(entry["role"]):
        if entry.get("steps"):
            with st.expander("View Agent Tool Execution Trace", expanded=False):
                for s in entry["steps"]:
                    st.markdown(s)
        st.markdown(entry["content"])

if prompt := st.chat_input("Ask SchemaForge to profile, audit, or clean data..."):
    st.session_state.ui_chat.append({"role": "user", "content": prompt})
    with st.chat_message("user"):
        st.markdown(prompt)

    with st.chat_message("assistant"):
        recorded_steps: list[str] = []
        final_answer = ""

        with st.status("Agent working on DuckDB pipeline...", expanded=True) as status:
            for event in stream_agent_turn(prompt, st.session_state.messages, model=model_name):
                if event["type"] == "tool_call":
                    line = f"**Step {event['step']} — `{event['name']}`**\n```json\n{event['args']}\n```"
                    recorded_steps.append(line)
                    st.markdown(line)
                elif event["type"] == "tool_result":
                    res_line = f"*Result:* `{event['output'][:300]}`"
                    recorded_steps.append(res_line)
                    st.markdown(res_line)
                elif event["type"] == "final":
                    final_answer = event["content"]
                    status.update(label="Pipeline task complete", state="complete", expanded=False)

        st.markdown(final_answer)
        st.session_state.ui_chat.append(
            {"role": "assistant", "content": final_answer, "steps": recorded_steps}
        )
        st.rerun()