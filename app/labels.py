"""Spanish names of the enumerations, shared by the panel and the exported files."""

from app.models import Role, TicketPriority, TicketStatus

ROLE_LABELS = {
    Role.GLOBAL_ADMIN: "Administrador global",
    Role.ORG_ADMIN: "Administrador de organización",
    Role.AGENT: "Agente de soporte",
    Role.CLIENT: "Cliente",
}
PRIORITY_LABELS = {
    TicketPriority.LOW: "Baja",
    TicketPriority.MEDIUM: "Media",
    TicketPriority.HIGH: "Alta",
    TicketPriority.URGENT: "Urgente",
}
STATUS_LABELS = {
    TicketStatus.OPEN: "Abierto",
    TicketStatus.IN_PROGRESS: "En progreso",
    TicketStatus.ON_HOLD: "En espera",
    TicketStatus.RESOLVED: "Resuelto",
    TicketStatus.CLOSED: "Cerrado",
}
