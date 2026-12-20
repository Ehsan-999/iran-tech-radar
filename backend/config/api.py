"""Shared API plumbing: pagination envelope and a uniform error format."""

from rest_framework.pagination import PageNumberPagination
from rest_framework.response import Response
from rest_framework.views import exception_handler as drf_exception_handler


class StandardPagination(PageNumberPagination):
    page_size = 10
    page_size_query_param = "page_size"
    max_page_size = 100

    def get_paginated_response(self, data):
        return Response(
            {
                "count": self.page.paginator.count,
                "page": self.page.number,
                "page_size": self.get_page_size(self.request),
                "total_pages": self.page.paginator.num_pages,
                "next": self.get_next_link(),
                "previous": self.get_previous_link(),
                "results": data,
            }
        )

    def get_paginated_response_schema(self, schema):
        return {
            "type": "object",
            "required": ["count", "page", "page_size", "total_pages", "results"],
            "properties": {
                "count": {"type": "integer", "example": 50},
                "page": {"type": "integer", "example": 1},
                "page_size": {"type": "integer", "example": 10},
                "total_pages": {"type": "integer", "example": 5},
                "next": {
                    "type": "string",
                    "nullable": True,
                    "format": "uri",
                    "example": "http://localhost:8000/api/jobs/?page=2",
                },
                "previous": {
                    "type": "string",
                    "nullable": True,
                    "format": "uri",
                    "example": None,
                },
                "results": schema,
            },
        }


def api_exception_handler(exc, context):
    """Wrap every DRF error as {"error": {"status_code", "message", "details"}}."""
    response = drf_exception_handler(exc, context)
    if response is None:
        return None

    data = response.data
    if isinstance(data, dict) and "detail" in data:
        message = str(data["detail"])
        details = None
    else:
        message = "Invalid request parameters."
        details = data

    response.data = {
        "error": {
            "status_code": response.status_code,
            "message": message,
            "details": details,
        }
    }
    return response
