from fastapi import APIRouter, BackgroundTasks, Request, Response, status

from app.models import TokenKind
from app.routers.deps import ApiAuth, AuthServiceDep, ClientIp, UserServiceDep
from app.schemas.auth import (
    LoginRequest,
    MessageResponse,
    ProfileUpdate,
    RecoveryConfirmRequest,
    RecoveryRequest,
    RegisterRequest,
    TokenResponse,
    UserResponse,
)

router = APIRouter(prefix="/api/v1/auth", tags=["auth"])

REGISTRATION_ACCEPTED = (
    "Solicitud recibida. Si el correo no estaba registrado, la cuenta ya está disponible."
)
RECOVERY_ACCEPTED = "Si existe una cuenta con ese correo, hemos enviado un código."


@router.post("/register", status_code=status.HTTP_202_ACCEPTED, response_model=MessageResponse)
def register(
    payload: RegisterRequest,
    request: Request,
    background: BackgroundTasks,
    service: AuthServiceDep,
    ip: ClientIp,
):
    message = service.register(
        payload.email, payload.name, payload.password.get_secret_value(), ip
    )
    background.add_task(request.app.state.email_sender.send, message)
    return MessageResponse(detail=REGISTRATION_ACCEPTED)


@router.post("/login", response_model=TokenResponse)
def login(payload: LoginRequest, service: AuthServiceDep, ip: ClientIp):
    token = service.login(
        payload.email, payload.password.get_secret_value(), ip, TokenKind.API
    )
    return TokenResponse(access_token=token.value, expires_at=token.expires_at)


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(auth: ApiAuth, service: AuthServiceDep):
    service.logout(auth.token_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/me", response_model=UserResponse)
def me(auth: ApiAuth):
    return auth.user


@router.patch("/me", response_model=UserResponse)
def update_me(payload: ProfileUpdate, auth: ApiAuth, service: UserServiceDep):
    return service.update_profile(auth.user.id, payload.model_dump())


@router.post(
    "/password-recovery",
    status_code=status.HTTP_202_ACCEPTED,
    response_model=MessageResponse,
)
def request_recovery(
    payload: RecoveryRequest,
    request: Request,
    background: BackgroundTasks,
    service: AuthServiceDep,
    ip: ClientIp,
):
    message = service.request_password_reset(payload.email, ip)
    if message is not None:
        background.add_task(request.app.state.email_sender.send, message)
    return MessageResponse(detail=RECOVERY_ACCEPTED)


@router.post("/password-recovery/confirm", response_model=MessageResponse)
def confirm_recovery(payload: RecoveryConfirmRequest, service: AuthServiceDep, ip: ClientIp):
    service.reset_password(
        payload.email, payload.code, payload.new_password.get_secret_value(), ip
    )
    return MessageResponse(detail="Contraseña actualizada. Ya puedes iniciar sesión.")
