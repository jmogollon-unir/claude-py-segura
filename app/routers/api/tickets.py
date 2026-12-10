from math import ceil
from typing import Annotated

from fastapi import APIRouter, Query, Response, status

from app.routers.deps import ApiAuth, ObjectId, TicketServiceDep
from app.schemas.tickets import (
    AssigneeUpdate,
    StatusCounts,
    StatusUpdate,
    TicketCreate,
    TicketPage,
    TicketQuery,
    TicketResponse,
    TicketUpdate,
)

router = APIRouter(prefix="/api/v1/tickets", tags=["tickets"])


@router.post("", status_code=status.HTTP_201_CREATED, response_model=TicketResponse)
def create_ticket(payload: TicketCreate, auth: ApiAuth, service: TicketServiceDep):
    return service.create(auth.user.id, payload)


@router.get("", response_model=TicketPage)
def list_tickets(
    query: Annotated[TicketQuery, Query()], auth: ApiAuth, service: TicketServiceDep
):
    items, total = service.search(auth.user.id, query)
    return TicketPage(
        items=[TicketResponse.model_validate(item) for item in items],
        total=total,
        page=query.page,
        page_size=query.page_size,
        pages=ceil(total / query.page_size),
    )


# Declared before "/{ticket_id}" so the literal path is not read as an id.
@router.get("/count-by-status", response_model=StatusCounts)
def count_by_status(auth: ApiAuth, service: TicketServiceDep):
    counts = service.count_by_status(auth.user.id)
    return StatusCounts(counts=counts, total=sum(counts.values()))


@router.get("/{ticket_id}", response_model=TicketResponse)
def get_ticket(ticket_id: ObjectId, auth: ApiAuth, service: TicketServiceDep):
    return service.get(auth.user.id, ticket_id)


@router.patch("/{ticket_id}", response_model=TicketResponse)
def update_ticket(
    ticket_id: ObjectId, payload: TicketUpdate, auth: ApiAuth, service: TicketServiceDep
):
    return service.update(auth.user.id, ticket_id, payload.model_dump(exclude_unset=True))


@router.put("/{ticket_id}/status", response_model=TicketResponse)
def change_status(
    ticket_id: ObjectId, payload: StatusUpdate, auth: ApiAuth, service: TicketServiceDep
):
    return service.change_status(auth.user.id, ticket_id, payload.status)


@router.put("/{ticket_id}/assignee", response_model=TicketResponse)
def assign_agent(
    ticket_id: ObjectId, payload: AssigneeUpdate, auth: ApiAuth, service: TicketServiceDep
):
    return service.assign(auth.user.id, ticket_id, payload.assignee_id)


@router.delete("/{ticket_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_ticket(ticket_id: ObjectId, auth: ApiAuth, service: TicketServiceDep):
    service.delete(auth.user.id, ticket_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
