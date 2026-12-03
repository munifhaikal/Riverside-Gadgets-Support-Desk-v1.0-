"""Streamlit entry point for Riverside Gadgets Support Desk Portal."""

import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import streamlit as st

from backend import case_store, db, order_service, support_workflow, user_service
from frontend import auth_views, customer_portal, staff_portal

st.set_page_config(
    page_title="Support desk portal",
    page_icon=":material/support_agent:",
    layout="wide",
)

db.apply_schema()
order_service.ensure_seed_orders()
user_service.ensure_seed_users()
case_store.ensure_seed_cases()


@st.cache_resource
def get_graph():
    return support_workflow.build_graph()


def main() -> None:
    app_graph = get_graph()
    user = user_service.validate_session(st.session_state.get("session_token"))
    if not user:
        st.session_state.pop("session_token", None)
        st.session_state.pop("user", None)
        auth_views.render_auth_gate()
        return

    if user.get("role") == "emp":
        staff_portal.render_staff_portal(user, app_graph)
    else:
        customer_portal.render_customer_portal(user, app_graph)


if __name__ == "__main__":
    main()
