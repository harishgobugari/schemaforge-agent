import json
import random
import shutil
import subprocess
import sys

import duckdb
import streamlit as st

from schemaforge.agent import DEFAULT_MODEL, SYSTEM_PROMPT, stream_agent_turn
from schemaforge.guardrails import BRONZE_DIR, SILVER_DIR

st.set_page_config(page_title="SchemaForge DE Agent", layout="wide")
st.title("SchemaForge — Autonomous Data Engineering Agent")

# --- Auto-generate data on first load per session ---
if "data_initialized" not in st.session_state:
    # 1. Clean data/bronze and data/silver
    if BRONZE_DIR.exists():
        shutil.rmtree(BRONZE_DIR)
    if SILVER_DIR.exists():
        shutil.rmtree(SILVER_DIR)
    BRONZE_DIR.mkdir(parents=True, exist_ok=True)
    SILVER_DIR.mkdir(parents=True, exist_ok=True)

    # 2. Run scripts/generate_messy_data.py via subprocess passing random domains
    all_domains = ["taxi", "ecommerce", "oil_gas", "shipping", "streaming"]
    n_domains = random.randint(1, len(all_domains))
    chosen_domains = random.sample(all_domains, n_domains)

    cmd = [sys.executable, "scripts/generate_messy_data.py", "--domains"] + chosen_domains + ["--out", str(BRONZE_DIR.parent)]
    subprocess.run(cmd, check=True)

    st.session_state.data_initialized = True

BRONZE_DIR.mkdir(parents=True, exist_ok=True)
SILVER_DIR.mkdir(parents=True, exist_ok=True)

# Load manifest context for the agent
manifest_path = BRONZE_DIR.parent / "manifest.json"
manifest_context = ""
if manifest_path.exists():
    try:
        manifest_data = json.loads(manifest_path.read_text())
        domains_info = manifest_data.get("domains", {})
        domain_details = []
        for dname, dinfo in domains_info.items():
            comp = dinfo.get("business_context", {}).get("company", dname)
            files = [f["file"] for f in dinfo.get("files", [])]
            issues = dinfo.get("injected_issues", {})
            domain_details.append(f"- Domain: {dname.upper()} (Company: {comp}), Files: {files}, Injected Issues: {list(issues.keys())}")
        
        if len(domains_info) == 5:
            scope_desc = "All 5 business domains (Taxi, E-commerce, Oil & Gas, Shipping, and Streaming) are fully generated and active in the lakehouse."
        else:
            scope_desc = f"Active generated domains in the lakehouse: {list(domains_info.keys())}."

        if domain_details:
            manifest_context = (
                f"\n\n[Lakehouse Context & Answer Key Overview]\n"
                f"{scope_desc}\n"
                f"Detailed Domain Breakdown:\n" + "\n".join(domain_details) + "\n"
                "Refer to 'data/manifest.json' for full injected error details, row counts, and ground-truth answer keys. "
                "Use this context when profiling, auditing, or cleaning data across any of these domains."
            )
    except (json.JSONDecodeError, OSError):
        pass

# Initialize session state
if "messages" not in st.session_state:
    st.session_state.messages = [{"role": "system", "content": SYSTEM_PROMPT + manifest_context}]
if "ui_chat" not in st.session_state:
    st.session_state.ui_chat = []


# --- SIDEBAR: File Upload & Silver Table Preview ---
with st.sidebar:
    st.header("Data Lakehouse Explorer")
    model_name = st.text_input("Groq Model", value=DEFAULT_MODEL)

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

    st.markdown("---")
    st.subheader("💡 Sample Prompts & Quick Start")
    
    # Base general questions
    sample_questions = [
        "Select a sample question...",
        "List all bronze files in the lakehouse and profile their schemas.",
        "Check data quality across our bronze files and identify any missing values or duplicates."
    ]

    # Domain-specific questions based on active manifest
    if manifest_path.exists():
        try:
            m_data = json.loads(manifest_path.read_text())
            active_doms = list(m_data.get("domains", {}).keys())
            if "taxi" in active_doms:
                sample_questions.append("Profile the bronze taxi trips and drivers files, check for dropoff before pickup anomalies, and clean/materialize them to silver.")
                sample_questions.append("Run a SQL query on taxi trips to find average fare amounts by payment type and peak hours.")
            if "ecommerce" in active_doms:
                sample_questions.append("Audit the ecommerce orders and customers datasets for orphan foreign keys or invalid emails, then clean and materialize to silver.")
                sample_questions.append("Analyze ecommerce order totals against item lines and summarize total revenue by country.")
            if "oil_gas" in active_doms:
                sample_questions.append("Analyze the oil and gas sensor readings and daily production files, detect pressure spikes, and curate a clean silver table.")
                sample_questions.append("Query daily production by well basin and compute cumulative oil production.")
            if "shipping" in active_doms:
                sample_questions.append("Inspect the shipping vessels and shipments datasets for delay anomalies or mixed units, and save a clean silver version.")
                sample_questions.append("Calculate average shipment delay hours grouped by origin and destination ports.")
            if "streaming" in active_doms:
                sample_questions.append("Examine the streaming watch events and user billing records, handle schema drift, and materialize clean silver data.")
                sample_questions.append("Profile streaming user engagement by device type and plan subscription level.")
        except (json.JSONDecodeError, OSError):
            pass

    st.markdown("Click any sample question below to instantly ask the agent:")
    for sq in sample_questions[1:]:  # skip placeholder
        if st.button(sq, key=f"btn_prompt_{hash(sq)}"):
            st.session_state.pending_prompt = sq
            st.rerun()



# --- MAIN PANEL: Chat & Live Agent Execution Trace ---
for entry in st.session_state.ui_chat:
    with st.chat_message(entry["role"]):
        if entry.get("steps"):
            with st.expander("View Agent Tool Execution Trace", expanded=False):
                for s in entry["steps"]:
                    st.markdown(s)
        st.markdown(entry["content"])

# Check if a sample prompt was triggered from sidebar
chat_input_default = ""
if "pending_prompt" in st.session_state and st.session_state.pending_prompt:
    chat_input_default = st.session_state.pending_prompt
    del st.session_state.pending_prompt

if prompt := st.chat_input("Ask SchemaForge to profile, audit, or clean data...", key="chat_input_field"):
    pass
elif chat_input_default:
    prompt = chat_input_default
else:
    prompt = None

if prompt:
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
