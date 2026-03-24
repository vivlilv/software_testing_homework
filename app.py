from flask import Flask, render_template, redirect, url_for, flash, request, abort
from flask_login import (
    LoginManager,
    login_user,
    logout_user,
    login_required,
    current_user,
)
from models import db, User, Card, UserCard, Murloc, Beast, Pirate, CARD_TYPE_MAP

# ---------------------------------------------------------------------------
# App factory
# ---------------------------------------------------------------------------


def create_app() -> Flask:
    app = Flask(__name__)

    # ---------------------------------------------------------------- config
    app.config["SECRET_KEY"] = "change-me-before-production"
    app.config["SQLALCHEMY_DATABASE_URI"] = "sqlite:///hearthstone.db"
    app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False

    # --------------------------------------------------------- extensions
    db.init_app(app)

    login_manager = LoginManager(app)
    login_manager.login_view = "login"
    login_manager.login_message = "Please log in to continue."
    login_manager.login_message_category = "warning"

    @login_manager.user_loader
    def load_user(user_id: str) -> User | None:
        return db.session.get(User, int(user_id))

    # --------------------------------------------------------- register blueprints / routes
    register_auth_routes(app)
    register_user_routes(app)
    register_admin_routes(app)

    # ---------------------------------------------------- create tables + seed
    with app.app_context():
        db.create_all()
        seed_db()

    return app


# ---------------------------------------------------------------------------
# Auth routes  —  /register  /login  /logout
# ---------------------------------------------------------------------------


def register_auth_routes(app: Flask) -> None:

    @app.route("/")
    def index():
        if current_user.is_authenticated:
            return redirect(url_for("shop"))
        return redirect(url_for("login"))

    # ---------------------------------------------------------------- register
    @app.route("/register", methods=["GET", "POST"])
    def register():
        if current_user.is_authenticated:
            return redirect(url_for("shop"))

        if request.method == "POST":
            username = request.form.get("username", "").strip()
            password = request.form.get("password", "").strip()

            if not username or not password:
                flash("Username and password are required.", "danger")
                return render_template("register.html")

            if User.query.filter_by(username=username).first():
                flash("Username already taken.", "danger")
                return render_template("register.html")

            user = User(username=username, gold=10)
            user.set_password(password)
            db.session.add(user)
            db.session.commit()
            flash("Account created! You can now log in.", "success")
            return redirect(url_for("login"))

        return render_template("register.html")

    # ------------------------------------------------------------------ login
    @app.route("/login", methods=["GET", "POST"])
    def login():
        if current_user.is_authenticated:
            return redirect(url_for("shop"))

        if request.method == "POST":
            username = request.form.get("username", "").strip()
            password = request.form.get("password", "").strip()
            user = User.query.filter_by(username=username).first()

            if user and user.check_password(password):
                login_user(user)
                flash(f"Welcome back, {user.username}!", "success")
                next_page = request.args.get("next")
                return redirect(next_page or url_for("shop"))

            flash("Invalid username or password.", "danger")

        return render_template("login.html")

    # ----------------------------------------------------------------- logout
    @app.route("/logout")
    @login_required
    def logout():
        logout_user()
        flash("You have been logged out.", "info")
        return redirect(url_for("login"))


# ---------------------------------------------------------------------------
# User routes  —  /shop  /buy/<id>  /collection  /sell/<id>
# ---------------------------------------------------------------------------


def register_user_routes(app: Flask) -> None:

    # ------------------------------------------------------------------- shop
    @app.route("/shop")
    @login_required
    def shop():
        type_filter = request.args.get("type", "")
        tier_filter = request.args.get("tier", "")

        query = Card.query.filter_by(is_available=True)

        if type_filter in CARD_TYPE_MAP:
            query = query.filter(Card.card_type == type_filter)

        if tier_filter.isdigit() and 1 <= int(tier_filter) <= 6:
            query = query.filter(Card.tier == int(tier_filter))

        cards = query.order_by(Card.tier, Card.cost).all()

        return render_template(
            "shop.html",
            cards=cards,
            type_filter=type_filter,
            tier_filter=tier_filter,
        )

    # -------------------------------------------------------------------- buy
    @app.route("/buy/<int:card_id>", methods=["POST"])
    @login_required
    def buy(card_id: int):
        card = db.session.get(Card, card_id)

        if not card or not card.is_available:
            flash("Card not found or no longer available.", "danger")
            return redirect(url_for("shop"))

        try:
            current_user.buy(card)
            db.session.commit()
            flash(f"You bought {card.name}! (-{card.cost} gold)", "success")
        except ValueError as e:
            flash(str(e), "danger")

        return redirect(url_for("shop"))

    # ------------------------------------------------------------- collection
    @app.route("/collection")
    @login_required
    def collection():
        user_cards = (
            UserCard.query.filter_by(user_id=current_user.id)
            .join(Card)
            .order_by(Card.tier, Card.name)
            .all()
        )
        return render_template("collection.html", user_cards=user_cards)

    # ------------------------------------------------------------------- sell
    @app.route("/sell/<int:user_card_id>", methods=["POST"])
    @login_required
    def sell(user_card_id: int):
        user_card = db.session.get(UserCard, user_card_id)

        if not user_card or user_card.user_id != current_user.id:
            flash("Card not found in your collection.", "danger")
            return redirect(url_for("collection"))

        refund = current_user.sell(user_card)
        db.session.commit()
        flash(f"Card sold for {refund} gold!", "success")
        return redirect(url_for("collection"))


# ---------------------------------------------------------------------------
# Admin routes  —  /admin  /admin/add  /admin/edit/<id>  /admin/delete/<id>
# ---------------------------------------------------------------------------


def _card_from_form(form) -> Card | None:
    """Parse the admin card form and return a new Card instance, or None on error."""
    try:
        card_type = form["card_type"].strip().lower()
        cls = CARD_TYPE_MAP.get(card_type)
        if not cls:
            flash(f"Unknown card type: {card_type!r}", "danger")
            return None

        card = cls(
            name=form["name"].strip(),
            hp=int(form["hp"]),
            attack=int(form["attack"]),
            tier=int(form["tier"]),
            cost=int(form["cost"]),
            description=form.get("description", "").strip(),
            is_available="is_available" in form,
        )
        card.validate()
        return card
    except (KeyError, ValueError) as e:
        flash(f"Form error: {e}", "danger")
        return None


def admin_required(f):
    """Decorator that blocks non-admins from admin routes."""
    from functools import wraps

    @wraps(f)
    def decorated(*args, **kwargs):
        if not current_user.is_authenticated or not current_user.is_admin:
            abort(403)
        return f(*args, **kwargs)

    return decorated


def register_admin_routes(app: Flask) -> None:

    # --------------------------------------------------------------- dashboard
    @app.route("/admin")
    @login_required
    @admin_required
    def admin_dashboard():
        cards = Card.query.order_by(Card.tier, Card.card_type).all()
        users = User.query.order_by(User.username).all()
        return render_template("admin/dashboard.html", cards=cards, users=users)

    # ---------------------------------------------------------------- add card
    @app.route("/admin/add", methods=["GET", "POST"])
    @login_required
    @admin_required
    def admin_add_card():
        if request.method == "POST":
            card = _card_from_form(request.form)
            if card:
                db.session.add(card)
                db.session.commit()
                flash(f"Card '{card.name}' added!", "success")
                return redirect(url_for("admin_dashboard"))

        return render_template(
            "admin/card_form.html",
            action="Add",
            card=None,
            card_types=list(CARD_TYPE_MAP.keys()),
        )

    # --------------------------------------------------------------- edit card
    @app.route("/admin/edit/<int:card_id>", methods=["GET", "POST"])
    @login_required
    @admin_required
    def admin_edit_card(card_id: int):
        card = db.session.get(Card, card_id)
        if not card:
            flash("Card not found.", "danger")
            return redirect(url_for("admin_dashboard"))

        if request.method == "POST":
            try:
                card.name = request.form["name"].strip()
                card.hp = int(request.form["hp"])
                card.attack = int(request.form["attack"])
                card.tier = int(request.form["tier"])
                card.cost = int(request.form["cost"])
                card.description = request.form.get("description", "").strip()
                card.is_available = "is_available" in request.form
                card.validate()
                db.session.commit()
                flash(f"Card '{card.name}' updated!", "success")
                return redirect(url_for("admin_dashboard"))
            except (ValueError, KeyError) as e:
                flash(f"Error: {e}", "danger")

        return render_template(
            "admin/card_form.html",
            action="Edit",
            card=card,
            card_types=list(CARD_TYPE_MAP.keys()),
        )

    # ------------------------------------------------------------- delete card
    @app.route("/admin/delete/<int:card_id>", methods=["POST"])
    @login_required
    @admin_required
    def admin_delete_card(card_id: int):
        card = db.session.get(Card, card_id)
        if not card:
            flash("Card not found.", "danger")
        else:
            db.session.delete(card)
            db.session.commit()
            flash(f"Card '{card.name}' deleted.", "info")
        return redirect(url_for("admin_dashboard"))

    # --------------------------------------------------------------- 403 page
    @app.errorhandler(403)
    def forbidden(_):
        return render_template("403.html"), 403


# ---------------------------------------------------------------------------
# Seed  —  only runs if the DB is empty
# ---------------------------------------------------------------------------


def seed_db() -> None:
    if Card.query.first():
        return  # already seeded

    # ---------------------------------------------------------- admin account
    if not User.query.filter_by(username="admin").first():
        admin = User(username="admin", is_admin=True, gold=9999)
        admin.set_password("admin123")
        db.session.add(admin)

    # ----------------------------------------------------------------- murlocs
    murlocs = [
        Murloc.create(
            "Murloc Tidecaller",
            hp=1,
            attack=1,
            tier=1,
            description="Whenever a Murloc is summoned, gain +1 Attack.",
        ),
        Murloc.create(
            "Murloc Warleader",
            hp=3,
            attack=3,
            tier=2,
            description="Your other Murlocs have +2 Attack.",
            cost=3,
        ),
        Murloc.create(
            "Megafin",
            hp=4,
            attack=4,
            tier=5,
            description="Battlecry: Fill your hand with random Murlocs.",
            cost=5,
        ),
    ]

    # ------------------------------------------------------------------ beasts
    beasts = [
        Beast.create(
            "Alleycat",
            hp=1,
            attack=1,
            tier=1,
            description="Battlecry: Summon a 1/1 Cat.",
        ),
        Beast.create(
            "Infested Wolf",
            hp=3,
            attack=3,
            tier=2,
            description="Deathrattle: Summon two 1/1 Spiders.",
            cost=3,
        ),
        Beast.create(
            "Mama Bear",
            hp=4,
            attack=4,
            tier=5,
            description="Whenever you summon a Beast, give it +5/+5.",
            cost=5,
        ),
    ]

    # ----------------------------------------------------------------- pirates
    pirates = [
        Pirate.create(
            "Southsea Captain",
            hp=3,
            attack=3,
            tier=2,
            description="Your other Pirates have +1/+1.",
            cost=4,
        ),
        Pirate.create(
            "Bloodsail Cannoneer",
            hp=3,
            attack=2,
            tier=3,
            description="Whenever you attack with your hero, give your Pirates +1 Attack.",
            cost=4,
        ),
        Pirate.create(
            "Hoggar",
            hp=6,
            attack=6,
            tier=6,
            description="At the end of your turn, summon two 1/1 Pirates.",
            cost=6,
        ),
    ]

    db.session.add_all(murlocs + beasts + pirates)
    db.session.commit()
    print("✅  Database seeded.")


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    app = create_app()
    app.run(debug=True)
