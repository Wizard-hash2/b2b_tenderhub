import os
import uuid
from datetime import datetime
from functools import wraps
from typing import Any, Dict, Optional

from flask import (
    Flask,
    abort,
    flash,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from werkzeug.security import check_password_hash, generate_password_hash

import db

app = Flask(__name__)
app.config["SECRET_KEY"] = os.getenv("B2B_SECRET_KEY", "dev-secret-change-me")


def _to_uuid(value: str) -> uuid.UUID:
    return uuid.UUID(value)


def current_user() -> Optional[Dict[str, Any]]:
    user_id = session.get("user_id")
    if not user_id:
        return None
    return {
        "user_id": user_id,
        "email": session.get("email", ""),
        "full_name": session.get("full_name", ""),
        "company_name": session.get("company_name", ""),
        "role": session.get("role", ""),
    }


def login_user(user: Dict[str, Any]) -> None:
    session["user_id"] = str(user["user_id"])
    session["email"] = user["email"]
    session["full_name"] = user["full_name"]
    session["company_name"] = user["company_name"]
    session["role"] = user["role"]


def auth_required(view_func):
    @wraps(view_func)
    def wrapped(*args, **kwargs):
        if not current_user():
            flash("Please log in first.", "error")
            return redirect(url_for("login"))
        return view_func(*args, **kwargs)

    return wrapped


def role_required(role: str):
    def decorator(view_func):
        @wraps(view_func)
        def wrapped(*args, **kwargs):
            user = current_user()
            if not user:
                flash("Please log in first.", "error")
                return redirect(url_for("login"))
            if user.get("role") != role:
                abort(403)
            return view_func(*args, **kwargs)

        return wrapped

    return decorator


@app.context_processor
def inject_globals():
    return {"current_user": current_user()}


@app.route("/")
def home():
    user = current_user()
    if not user:
        return render_template("index.html")
    if user["role"] == "buyer":
        return redirect(url_for("buyer_dashboard"))
    return redirect(url_for("supplier_dashboard"))


@app.route("/signup", methods=["GET", "POST"])
def signup():
    if request.method == "POST":
        full_name = request.form.get("full_name", "").strip()
        company_name = request.form.get("company_name", "").strip()
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        role = request.form.get("role", "").strip().lower()

        if role not in {"buyer", "supplier"}:
            flash("Role must be buyer or supplier.", "error")
            return redirect(url_for("signup"))

        if not (full_name and company_name and email and password):
            flash("All fields are required.", "error")
            return redirect(url_for("signup"))

        if len(password) < 8:
            flash("Password must be at least 8 characters.", "error")
            return redirect(url_for("signup"))

        user = db.create_user(
            email=email,
            full_name=full_name,
            company_name=company_name,
            role=role,
            password_hash=generate_password_hash(password),
        )
        if not user:
            flash("Account already exists for this email.", "error")
            return redirect(url_for("signup"))

        login_user(user)
        flash("Welcome to B2B TenderHub.", "success")
        if role == "buyer":
            return redirect(url_for("buyer_dashboard"))
        return redirect(url_for("supplier_dashboard"))

    return render_template("signup.html")


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")

        user = db.get_user_by_email(email)
        if (
            not user
            or not check_password_hash(user["password_hash"], password)
        ):
            flash("Invalid email or password.", "error")
            return redirect(url_for("login"))

        login_user(user)
        flash("Logged in successfully.", "success")
        if user["role"] == "buyer":
            return redirect(url_for("buyer_dashboard"))
        return redirect(url_for("supplier_dashboard"))

    return render_template("login.html")


@app.route("/logout")
def logout():
    session.clear()
    flash("You have logged out.", "success")
    return redirect(url_for("home"))


@app.route("/buyer/dashboard")
@role_required("buyer")
def buyer_dashboard():
    user = current_user()
    rfqs = db.get_rfqs_for_buyer(_to_uuid(user["user_id"]))
    return render_template("buyer_dashboard.html", rfqs=rfqs)


@app.route("/supplier/dashboard")
@role_required("supplier")
def supplier_dashboard():
    user = current_user()
    open_rfqs = db.get_open_rfqs()
    my_quotes = db.get_quotes_for_supplier(_to_uuid(user["user_id"]))
    return render_template(
        "supplier_dashboard.html",
        open_rfqs=open_rfqs,
        my_quotes=my_quotes,
    )


@app.route("/buyer/rfq/new", methods=["POST"])
@role_required("buyer")
def create_rfq():
    user = current_user()
    title = request.form.get("title", "").strip()
    description = request.form.get("description", "").strip()
    quantity_raw = request.form.get("quantity", "").strip()
    deadline_raw = request.form.get("deadline", "").strip()

    if not (title and description and quantity_raw and deadline_raw):
        flash("All RFQ fields are required.", "error")
        return redirect(url_for("buyer_dashboard"))

    try:
        quantity = int(quantity_raw)
    except ValueError:
        flash("Quantity must be a valid number.", "error")
        return redirect(url_for("buyer_dashboard"))

    if quantity <= 0:
        flash("Quantity must be greater than zero.", "error")
        return redirect(url_for("buyer_dashboard"))

    try:
        deadline = datetime.strptime(deadline_raw, "%Y-%m-%dT%H:%M")
    except ValueError:
        flash("Deadline format is invalid.", "error")
        return redirect(url_for("buyer_dashboard"))

    db.create_rfq(
        buyer_id=_to_uuid(user["user_id"]),
        buyer_company=user.get("company_name", "Unknown Buyer"),
        title=title,
        description=description,
        quantity=quantity,
        deadline=deadline,
    )

    flash("RFQ posted successfully.", "success")
    return redirect(url_for("buyer_dashboard"))


@app.route("/supplier/rfq/<uuid:rfq_id>/quote", methods=["POST"])
@role_required("supplier")
def submit_quote(rfq_id: uuid.UUID):
    user = current_user()
    amount_raw = request.form.get("amount", "").strip()
    currency = request.form.get("currency", "USD").strip().upper() or "USD"
    message = request.form.get("message", "").strip()

    try:
        amount = float(amount_raw)
    except ValueError:
        flash("Quote amount must be numeric.", "error")
        return redirect(url_for("supplier_dashboard"))

    if amount <= 0:
        flash("Quote amount must be greater than zero.", "error")
        return redirect(url_for("supplier_dashboard"))

    quote_id = db.create_quote(
        rfq_id=rfq_id,
        supplier_id=_to_uuid(user["user_id"]),
        supplier_name=user.get("full_name", "Supplier User"),
        supplier_company=user.get("company_name", "Supplier Company"),
        amount=amount,
        currency=currency,
        message=message,
    )

    if quote_id is None:
        flash(
            "Quote could not be submitted "
            "(RFQ closed or duplicate quote).",
            "error",
        )
    else:
        flash("Quote submitted successfully.", "success")

    return redirect(url_for("supplier_dashboard"))


@app.route("/buyer/rfq/<uuid:rfq_id>/quotes")
@role_required("buyer")
def buyer_rfq_quotes(rfq_id: uuid.UUID):
    user = current_user()
    rfq = db.get_rfq_by_id(rfq_id)
    if not rfq:
        abort(404)

    if str(rfq.get("buyer_id")) != user["user_id"]:
        abort(403)

    quotes = db.get_quotes_for_rfq(rfq_id)
    return render_template("rfq_quotes.html", rfq=rfq, quotes=quotes)


@app.route(
    "/buyer/rfq/<uuid:rfq_id>/quote/<uuid:quote_id>/decision",
    methods=["POST"],
)
@role_required("buyer")
def set_quote_decision(rfq_id: uuid.UUID, quote_id: uuid.UUID):
    user = current_user()
    action = request.form.get("action", "").strip().lower()
    decision = "accepted" if action == "accept" else "rejected"

    ok = db.set_quote_decision(
        rfq_id=rfq_id,
        buyer_id=_to_uuid(user["user_id"]),
        quote_id=quote_id,
        decision=decision,
    )

    if ok:
        flash(f"Quote {decision}.", "success")
    else:
        flash("Could not update quote decision.", "error")

    return redirect(url_for("buyer_rfq_quotes", rfq_id=rfq_id))


def bootstrap() -> None:
    db.init_db()


bootstrap()


if __name__ == "__main__":
    app.run(
        host="127.0.0.1",
        port=int(os.getenv("B2B_APP_PORT", "5100")),
        debug=True,
    )
