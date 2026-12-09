import re

MAX_PASSWORD_LENGTH = 128

_COMMON_WORDS = frozenset(
    {
        "admin", "administrador", "bienvenido", "changeme", "contrasena", "contraseña",
        "iloveyou", "letmein", "password", "passw", "qwerty", "qwertyuiop", "secreto",
        "ticketflow", "welcome",
    }
)


def password_problems(
    password: str, *, min_length: int, email: str, name: str = ""
) -> list[str]:
    problems: list[str] = []
    if len(password) < min_length:
        problems.append(f"Debe tener al menos {min_length} caracteres.")
    if len(password) > MAX_PASSWORD_LENGTH:
        problems.append(f"No puede superar los {MAX_PASSWORD_LENGTH} caracteres.")
    if not any(char.islower() for char in password):
        problems.append("Debe incluir una letra minúscula.")
    if not any(char.isupper() for char in password):
        problems.append("Debe incluir una letra mayúscula.")
    if not any(char.isdigit() for char in password):
        problems.append("Debe incluir un número.")
    if len(set(password)) < 5:
        problems.append("Debe usar al menos 5 caracteres distintos.")

    lowered = password.lower()
    letters_only = "".join(char for char in lowered if char.isalpha())
    if letters_only in _COMMON_WORDS:
        problems.append("Es una contraseña demasiado común.")

    personal = [email.partition("@")[0], *re.split(r"\s+", name)]
    if any(len(part) >= 3 and part.lower() in lowered for part in personal):
        problems.append("No puede contener tu nombre ni tu correo.")
    return problems
