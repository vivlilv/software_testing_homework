from flask_sqlalchemy import SQLAlchemy
from flask_login import UserMixin
from werkzeug.security import generate_password_hash, check_password_hash
from datetime import datetime

db = SQLAlchemy()


# ---------------------------------------------------------------------------
# User
# ---------------------------------------------------------------------------


class User(UserMixin, db.Model):
    __tablename__ = "users"

    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(80), unique=True, nullable=False)
    password = db.Column(db.String(256), nullable=False)
    gold = db.Column(db.Integer, default=10, nullable=False)
    is_admin = db.Column(db.Boolean, default=False, nullable=False)

    # one user  →  many UserCard rows
    collection = db.relationship(
        "UserCard", back_populates="owner", cascade="all, delete-orphan"
    )

    # ------------------------------------------------------------------ auth
    def set_password(self, raw: str) -> None:
        self.password = generate_password_hash(raw)

    def check_password(self, raw: str) -> bool:
        return check_password_hash(self.password, raw)

    # --------------------------------------------------------------- helpers
    def can_afford(self, card: "Card") -> bool:
        return self.gold >= card.cost

    def buy(self, card: "Card") -> "UserCard":
        """Deduct gold and add card to collection. Caller must commit."""
        if not self.can_afford(card):
            raise ValueError("Not enough gold.")
        self.gold -= card.cost
        entry = UserCard(owner=self, card=card)
        db.session.add(entry)
        return entry

    def sell(self, user_card: "UserCard") -> int:
        """Refund half the card cost and remove from collection."""
        refund = user_card.card.cost // 2
        self.gold += refund
        db.session.delete(user_card)
        return refund

    def __repr__(self) -> str:
        return f"<User {self.username!r} gold={self.gold} admin={self.is_admin}>"


# ---------------------------------------------------------------------------
# Card  (single-table inheritance)
# ---------------------------------------------------------------------------


class Card(db.Model):
    __tablename__ = "cards"

    # ----------------------------------------------------------------- cols
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(120), nullable=False)

    # discriminator column  →  drives polymorphism
    card_type = db.Column(db.String(20), nullable=False)

    hp = db.Column(db.Integer, nullable=False, default=1)
    attack = db.Column(db.Integer, nullable=False, default=1)
    tier = db.Column(db.Integer, nullable=False, default=1)  # 1–6
    description = db.Column(db.Text, default="")
    cost = db.Column(db.Integer, nullable=False, default=3)
    is_available = db.Column(db.Boolean, default=True, nullable=False)

    # reverse side of UserCard
    owners = db.relationship(
        "UserCard", back_populates="card", cascade="all, delete-orphan"
    )

    # ------------------------------------------------------------ polymorphism
    __mapper_args__ = {
        "polymorphic_on": card_type,
        "polymorphic_identity": "card",  # base fallback (never used directly)
    }

    # -------------------------------------------------------------- validation
    @staticmethod
    def _validate_tier(tier: int) -> None:
        if not (1 <= tier <= 6):
            raise ValueError(f"Tier must be 1–6, got {tier!r}.")

    @staticmethod
    def _validate_positive(value: int, field: str) -> None:
        if value < 1:
            raise ValueError(f"{field} must be at least 1, got {value!r}.")

    def validate(self) -> None:
        self._validate_tier(self.tier)
        self._validate_positive(self.hp, "HP")
        self._validate_positive(self.attack, "Attack")
        self._validate_positive(self.cost, "Cost")

    # ------------------------------------------------------------------ repr
    def __repr__(self) -> str:
        return (
            f"<{self.__class__.__name__} "
            f"{self.name!r} tier={self.tier} "
            f"hp={self.hp} atk={self.attack} cost={self.cost}>"
        )


# ---------------------------------------------------------------------------
# Concrete card types  (each just sets its polymorphic identity)
# ---------------------------------------------------------------------------


class Murloc(Card):
    __mapper_args__ = {"polymorphic_identity": "murloc"}

    # Murloc flavour: cheap, low stats, pack value at low tiers
    @classmethod
    def create(
        cls,
        name: str,
        hp: int,
        attack: int,
        tier: int,
        description: str = "",
        cost: int = 2,
    ) -> "Murloc":
        card = cls(
            name=name,
            hp=hp,
            attack=attack,
            tier=tier,
            description=description,
            cost=cost,
        )
        card.validate()
        return card


class Beast(Card):
    __mapper_args__ = {"polymorphic_identity": "beast"}

    # Beast flavour: balanced mid-game minions
    @classmethod
    def create(
        cls,
        name: str,
        hp: int,
        attack: int,
        tier: int,
        description: str = "",
        cost: int = 3,
    ) -> "Beast":
        card = cls(
            name=name,
            hp=hp,
            attack=attack,
            tier=tier,
            description=description,
            cost=cost,
        )
        card.validate()
        return card


class Pirate(Card):
    __mapper_args__ = {"polymorphic_identity": "pirate"}

    # Pirate flavour: high attack, costly
    @classmethod
    def create(
        cls,
        name: str,
        hp: int,
        attack: int,
        tier: int,
        description: str = "",
        cost: int = 4,
    ) -> "Pirate":
        card = cls(
            name=name,
            hp=hp,
            attack=attack,
            tier=tier,
            description=description,
            cost=cost,
        )
        card.validate()
        return card


# ---------------------------------------------------------------------------
# UserCard  (association / ownership table)
# ---------------------------------------------------------------------------


class UserCard(db.Model):
    """One row per card instance owned by a user (users can own duplicates)."""

    __tablename__ = "user_cards"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    card_id = db.Column(db.Integer, db.ForeignKey("cards.id"), nullable=False)
    acquired_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)

    owner = db.relationship("User", back_populates="collection")
    card = db.relationship("Card", back_populates="owners")

    def __repr__(self) -> str:
        return f"<UserCard user={self.user_id} card={self.card_id}>"


# ---------------------------------------------------------------------------
# Helper:  map card_type string  →  class   (useful in admin routes)
# ---------------------------------------------------------------------------

CARD_TYPE_MAP: dict[str, type[Card]] = {
    "murloc": Murloc,
    "beast": Beast,
    "pirate": Pirate,
}
