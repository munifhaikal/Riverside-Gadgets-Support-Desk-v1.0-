"""Authentication gate: Log in, PDPA account creation, and 6-digit Forgot password UI."""

import streamlit as st

from backend import user_service
from frontend import constants


def init_user_session(raw_token: str, user: dict) -> None:
    """Initialize Streamlit session state cleanly after successful sign-in."""
    st.session_state.session_token = raw_token
    st.session_state.user = user
    st.session_state.history = []
    st.session_state.thread_id = None
    st.session_state.ticket_text = ""
    st.session_state.order_form_seq = 0
    st.session_state.sample_idx = 0
    st.session_state.selected_pending_case_id = None


def sign_out() -> None:
    """Revoke server session, clear Streamlit state, and rerun to Auth Gate."""
    user_service.revoke_session(st.session_state.get("session_token"))
    st.session_state.clear()
    st.query_params.clear()
    st.rerun()


def _cancel_active_reset() -> None:
    fp = st.session_state.pop("fp_session", None)
    if fp and fp.get("reset_session_id"):
        user_service.cancel_password_reset(fp["reset_session_id"])


def _go_to_login(flash_msg: str | None = None) -> None:
    _cancel_active_reset()
    st.session_state._next_auth_view = "Log in"
    if flash_msg:
        st.session_state.auth_flash = flash_msg
    st.rerun()


def render_auth_gate() -> None:
    """Single-URL authentication gate with Log in, Create account, and 6-digit Forgot password."""
    st.title("Riverside Gadgets — Customer Support Portal")
    st.caption(
        "Authenticated access required before chatting or viewing orders (Malaysia PDPA protected)."
    )

    if pending_view := st.session_state.pop("_next_auth_view", None):
        st.session_state.auth_view = pending_view
    if "auth_view" not in st.session_state:
        st.session_state.auth_view = "Log in"

    view = (
        st.segmented_control(
            "Authentication mode",
            ["Log in", "Create account", "Forgot password"],
            key="auth_view",
            label_visibility="collapsed",
        )
        or "Log in"
    )

    # Leaving Forgot password invalidates any pending 6-digit reset code immediately.
    if view != "Forgot password" and st.session_state.get("fp_session"):
        _cancel_active_reset()

    if view == "Log in":
        if flash := st.session_state.pop("auth_flash", None):
            st.success(flash)

        with st.form("login_form"):
            email = st.text_input("Email", placeholder="mei@example.test")
            password = st.text_input("Password", type="password")
            submitted = st.form_submit_button("Log in", type="primary", width="stretch")
        if submitted:
            try:
                token, user = user_service.login_user(email, password)
            except user_service.AuthError as err:
                st.error(str(err))
            else:
                init_user_session(token, user)
                st.rerun()

        with st.expander("Demo accounts (customers & staff)"):
            st.markdown(
                f"Password for all demo accounts: `{user_service.DEMO_PASSWORD}`\n\n"
                "**Staff (`role: emp`) — redirects to Staff Work Page:**\n"
                f"- `{user_service.STAFF_EMAIL}` (Cases Dashboard, Orders Dashboard & Pending Approval)\n\n"
                "**Customers (`role: customer`) — redirects to Customer Support Portal:**\n"
                "- `mei@example.test` (Order `RG-1003`)\n"
                "- `daniel@example.test` (Order `RG-1002`)\n"
                "- `ravi@example.test` (Order `RG-1004`)\n"
                "- `sara@example.test` (Order `RG-1005`)\n"
                "- `aisha@example.test` (Order `RG-1001`)"
            )

    elif view == "Create account":
        with st.form("register_form"):
            name = st.text_input("Full name")
            reg_email = st.text_input("Email address")
            reg_pw = st.text_input("Password (min 8 chars)", type="password")
            reg_pw2 = st.text_input("Confirm password", type="password")
            st.info(constants.PDPA_ACCOUNT_NOTICE, icon=":material/privacy_tip:")
            consent = st.checkbox(
                "I have read the Malaysia PDPA notice and consent to my name and email being stored for support and orders.",
                value=False,
            )
            reg_submit = st.form_submit_button(
                "Create account", type="primary", width="stretch"
            )
        if reg_submit:
            try:
                created = user_service.register_user(
                    name, reg_email, reg_pw, reg_pw2, consent
                )
            except user_service.AuthError as err:
                st.error(str(err))
            else:
                _go_to_login(
                    f"Account created for {created['email']} ({created['user_id']}). You can log in now."
                )

        if st.button("Back to Log in", icon=":material/arrow_back:"):
            _go_to_login()

    elif view == "Forgot password":
        st.caption(
            f"Enter your email to receive a 6-digit verification code (valid for "
            f"{user_service.RESET_TOKEN_EXPIRY_MINUTES} minutes while you remain on this screen; "
            f"max {user_service.MAX_RESETS_PER_DAY} requests per 24 hours)."
        )
        fp = st.session_state.get("fp_session")

        if not fp:
            with st.form("forgot_request_form"):
                fp_email = st.text_input("Account email")
                fp_submit = st.form_submit_button(
                    "Send 6-digit verification code",
                    type="primary",
                    width="stretch",
                )
            if fp_submit:
                try:
                    res = user_service.request_password_reset(fp_email)
                except user_service.AuthError as err:
                    st.error(str(err))
                else:
                    st.session_state.fp_session = res
                    st.rerun()

            if st.button("Back to Log in", icon=":material/arrow_back:"):
                _go_to_login()

        elif not fp.get("verified"):
            st.info(fp["message"], icon=":material/pin:")
            if fp.get("demo_code"):
                with st.expander(
                    "Local demo 6-digit code (Gmail not sent to .test / unconfigured)",
                    expanded=True,
                ):
                    st.code(fp["demo_code"], language="text")

            with st.form("forgot_verify_code_form"):
                code_input = st.text_input(
                    "6-digit verification code", max_chars=6, placeholder="123456"
                )
                verify_submit = st.form_submit_button(
                    "Verify code",
                    type="primary",
                    width="stretch",
                )

            if verify_submit:
                try:
                    user_service.verify_reset_code(fp["reset_session_id"], code_input)
                except user_service.AuthError as err:
                    st.error(str(err))
                else:
                    fp["verified"] = True
                    st.rerun()

            c_back, c_resend = st.columns(2)
            if c_back.button(
                "Back to Log in",
                icon=":material/arrow_back:",
                width="stretch",
            ):
                _go_to_login()
            if c_resend.button(
                "Start over with another email",
                icon=":material/refresh:",
                width="stretch",
            ):
                _cancel_active_reset()
                st.rerun()
        else:
            st.success(
                f"6-digit code verified for **{fp['email']}**. Enter your new password below.",
                icon=":material/check_circle:",
            )
            with st.form("forgot_set_password_form"):
                new_pw = st.text_input("New password (min 8 chars)", type="password")
                confirm_pw = st.text_input("Confirm new password", type="password")
                reset_submit = st.form_submit_button(
                    "Reset password",
                    type="primary",
                    width="stretch",
                )

            if reset_submit:
                try:
                    user_service.complete_password_reset(
                        fp["reset_session_id"], new_pw, confirm_pw
                    )
                except user_service.AuthError as err:
                    st.error(str(err))
                else:
                    _go_to_login(
                        "Password updated and previous sessions revoked. Please log in with your new password."
                    )

            if st.button("Back to Log in", icon=":material/arrow_back:"):
                _go_to_login()

    st.stop()
