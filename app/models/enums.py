import enum


class Role(str, enum.Enum):
    admin = "admin"
    manager = "manager"
    cashier = "cashier"


class OrderStatus(str, enum.Enum):
    completed = "completed"
    cancelled = "cancelled"


class MovementReason(str, enum.Enum):
    initial = "initial"
    sale = "sale"
    restock = "restock"
    cancellation = "cancellation"
