from typing import Annotated

from fastapi import Depends, Request

from rental.core.database import SessionDep
from rental.modules.customers.repository import CustomerRepository
from rental.modules.customers.service import CustomerService


def get_customer_service(request: Request, session: SessionDep) -> CustomerService:
    return CustomerService(CustomerRepository(session), request.app.state.settings.default_language)


CustomerServiceDep = Annotated[CustomerService, Depends(get_customer_service)]
