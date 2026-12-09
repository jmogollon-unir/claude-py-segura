from fastapi import APIRouter, BackgroundTasks, Request, status

from app.routers.deps import (
    ApiAuth,
    ClientIp,
    InvitationServiceDep,
    ObjectId,
    OrganizationServiceDep,
    UserServiceDep,
)
from app.schemas.auth import UserResponse
from app.schemas.organizations import (
    InvitationAccept,
    InvitationCreate,
    InvitationResponse,
    MemberResponse,
    OrganizationCreate,
    OrganizationResponse,
    RoleUpdate,
)

router = APIRouter(prefix="/api/v1", tags=["organizations"])
MEMBER = "/organizations/{organization_id}/users/{user_id}"


@router.post(
    "/organizations",
    status_code=status.HTTP_201_CREATED,
    response_model=OrganizationResponse,
)
def create_organization(
    payload: OrganizationCreate, auth: ApiAuth, service: OrganizationServiceDep
):
    return service.create(auth.user.id, payload.slug, payload.name)


@router.get("/organizations", response_model=list[OrganizationResponse])
def list_organizations(auth: ApiAuth, service: OrganizationServiceDep):
    return service.list_all(auth.user.id)


@router.get("/organizations/{organization_id}", response_model=OrganizationResponse)
def get_organization(
    organization_id: ObjectId, auth: ApiAuth, service: OrganizationServiceDep
):
    return service.get(auth.user.id, organization_id)


@router.post(
    "/organizations/{organization_id}/deactivate", response_model=OrganizationResponse
)
def deactivate_organization(
    organization_id: ObjectId, auth: ApiAuth, service: OrganizationServiceDep
):
    return service.deactivate(auth.user.id, organization_id)


@router.get(
    "/organizations/{organization_id}/users",
    response_model=list[MemberResponse],
    tags=["users"],
)
def list_users(organization_id: ObjectId, auth: ApiAuth, service: UserServiceDep):
    return service.organization_members(auth.user.id, organization_id)[1]


@router.post(
    "/organizations/{organization_id}/invitations",
    status_code=status.HTTP_201_CREATED,
    response_model=InvitationResponse,
    tags=["invitations"],
)
def invite_user(
    organization_id: ObjectId,
    payload: InvitationCreate,
    request: Request,
    background: BackgroundTasks,
    auth: ApiAuth,
    service: InvitationServiceDep,
):
    invitation, message = service.invite(
        auth.user.id, organization_id, payload.email, payload.role
    )
    background.add_task(request.app.state.email_sender.send, message)
    return invitation


@router.post(
    "/invitations/accept",
    status_code=status.HTTP_201_CREATED,
    response_model=UserResponse,
    tags=["invitations"],
)
def accept_invitation(
    payload: InvitationAccept, service: InvitationServiceDep, ip: ClientIp
):
    return service.accept(
        payload.token, payload.name, payload.password.get_secret_value(), ip
    )


@router.patch(f"{MEMBER}/role", response_model=MemberResponse, tags=["users"])
def change_role(
    organization_id: ObjectId,
    user_id: ObjectId,
    payload: RoleUpdate,
    auth: ApiAuth,
    service: UserServiceDep,
):
    return service.change_role(auth.user.id, organization_id, user_id, payload.role)


@router.post(f"{MEMBER}/deactivate", response_model=MemberResponse, tags=["users"])
def deactivate_user(
    organization_id: ObjectId, user_id: ObjectId, auth: ApiAuth, service: UserServiceDep
):
    return service.deactivate(auth.user.id, organization_id, user_id)


@router.post(f"{MEMBER}/reactivate", response_model=MemberResponse, tags=["users"])
def reactivate_user(
    organization_id: ObjectId, user_id: ObjectId, auth: ApiAuth, service: UserServiceDep
):
    return service.reactivate(auth.user.id, organization_id, user_id)
