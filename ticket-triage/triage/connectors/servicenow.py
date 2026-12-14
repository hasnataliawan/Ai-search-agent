"""Create incidents in ServiceNow through the Table API.

Works with a free Personal Developer Instance (developer.servicenow.com).
"""

from __future__ import annotations

import requests

from ..models import ExternalTicket, TicketIn, TriageResult
from .base import ConnectorError, check_response, plain_description

# ServiceNow uses 1 = high, 2 = medium, 3 = low and computes its own priority from these two.
LEVEL_TO_SN = {"high": "1", "medium": "2", "low": "3"}
CATEGORY_TO_SN = {
    "access": "inquiry",
    "hardware": "hardware",
    "software": "software",
    "network": "network",
    "email_collaboration": "software",
    "security": "inquiry",
    "other": "inquiry",
}


class ServiceNowTicketSystem:
    name = "servicenow"

    def __init__(
        self,
        instance_url: str,
        user: str,
        password: str,
        session: requests.Session | None = None,
    ) -> None:
        if not (instance_url and user and password):
            raise ConnectorError("ServiceNow needs SERVICENOW_INSTANCE, SERVICENOW_USER and SERVICENOW_PASSWORD")
        self.instance_url = instance_url
        self.auth = (user, password)
        self.session = session or requests.Session()

    def build_payload(self, ticket: TicketIn, triage: TriageResult) -> dict:
        return {
            "short_description": f"[{triage.priority}] {triage.title}"[:160],
            "description": plain_description(ticket, triage),
            "impact": LEVEL_TO_SN[triage.impact],
            "urgency": LEVEL_TO_SN[triage.urgency],
            "category": CATEGORY_TO_SN[triage.category],
            "contact_type": "self-service",
        }

    def create(self, ticket: TicketIn, triage: TriageResult) -> ExternalTicket:
        response = self.session.post(
            f"{self.instance_url}/api/now/table/incident",
            auth=self.auth,
            json=self.build_payload(ticket, triage),
            headers={"Accept": "application/json"},
            timeout=20,
        )
        check_response(response, "ServiceNow create incident")
        result = response.json()["result"]
        url = f"{self.instance_url}/nav_to.do?uri=incident.do?sys_id={result['sys_id']}"
        return ExternalTicket(system="servicenow", key=result["number"], url=url)
