"""Exact minor-unit storage for desktop SQLite; hosted Numeric stays unchanged."""
from decimal import Decimal, ROUND_HALF_UP

from sqlalchemy import BigInteger, Numeric
from sqlalchemy.types import TypeDecorator

from app.core.config import settings


class ExactNumeric(TypeDecorator):
    impl = Numeric
    cache_ok = True

    def __init__(self, precision, scale):
        super().__init__(precision=precision, scale=scale)
        self.precision = precision
        self.scale = scale

    def load_dialect_impl(self, dialect):
        return dialect.type_descriptor(BigInteger() if self.scaled(dialect) else Numeric(self.precision, self.scale))

    def scaled(self, dialect):
        return settings.DESKTOP_MODE and dialect.name == "sqlite"

    def process_bind_param(self, value, dialect):
        if value is None or not self.scaled(dialect):
            return value
        value = Decimal(str(value))
        if not value.is_finite() or abs(value) >= Decimal(10) ** (self.precision - self.scale):
            raise ValueError("Amount or quantity is outside the supported range")
        return int((value * 10 ** self.scale).quantize(Decimal(1), rounding=ROUND_HALF_UP))

    def process_result_value(self, value, dialect):
        if value is None or not self.scaled(dialect):
            return value
        return Decimal(value) / 10 ** self.scale
