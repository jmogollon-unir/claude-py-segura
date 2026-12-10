class ServiceError(Exception):
    message = "No se pudo completar la operación."

    def __str__(self) -> str:
        return self.message


class InvalidCredentials(ServiceError):
    message = "Correo o contraseña incorrectos."


class NotAuthenticated(ServiceError):
    message = "Autenticación requerida."


class InvalidRecoveryCode(ServiceError):
    message = "El código no es válido o ha caducado."


class NotFound(ServiceError):
    message = "No encontrado."


class Forbidden(ServiceError):
    message = "No tienes permiso para realizar esta operación."


class Conflict(ServiceError):
    def __init__(self, message: str) -> None:
        super().__init__()
        self.message = message


class InvalidData(ServiceError):
    def __init__(self, message: str) -> None:
        super().__init__()
        self.message = message


class ExportTooLarge(ServiceError):
    def __init__(self, message: str) -> None:
        super().__init__()
        self.message = message


class InvalidInvitation(ServiceError):
    message = "La invitación no es válida o ha caducado."


class TooManyAttempts(ServiceError):
    message = "Demasiados intentos. Vuelve a intentarlo más tarde."

    def __init__(self, retry_after: int) -> None:
        super().__init__()
        self.retry_after = retry_after


class WeakPassword(ServiceError):
    message = "La contraseña no cumple los requisitos de seguridad."

    def __init__(self, problems: list[str]) -> None:
        super().__init__()
        self.problems = problems
